"""TIR (paso 5): capturas de la tabla del ticket del ciclo fuera de la
impresora, sin la impresora ni el backend.

- PDF del ciclo de la UI (`ui_qml/exportacion/pdf_ciclo.generar_pdf`, QPainter
  con la fuente de ancho fijo del sistema), que es lo que lleva el correo.
- PDF del paquete de liberación (`services/domain/exportacion/pdf_liberacion.
  ciclo_pdf`, Courier WinAnsi: las líneas de caja se dibujan como trazos).

No hay vista previa del ticket en QML (inventario, paso 1): la reimpresión
desde la UI va directo a la impresora. Las páginas se rasterizan con QtPdf y
se recorta la zona del ticket.

Uso:  python tests/banco/tir_capturas_ticket.py [carpeta_salida]
Plataforma offscreen; el resumen (`resumen.json`) lleva `fuentes_faltantes`
(debe quedar vacía: FOF) y si la fuente mono del PDF tiene los glifos.
"""

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "src"))

from autoclave.ui_qml import app as app_qml          # noqa: E402  (QT_QPA_FONTDIR)
from PySide6.QtCore import QPointF, QSize            # noqa: E402
from PySide6.QtGui import (QFontDatabase, QFontMetrics, QGuiApplication,  # noqa: E402
                           QImage, QPainter, QColor)
from PySide6.QtPdf import QPdfDocument                # noqa: E402

from autoclave.core.runtime import columnas_ticket as ct                   # noqa: E402
from autoclave.services.domain.exportacion import pdf_liberacion           # noqa: E402
from autoclave.services.domain.logging import ticket_formatter as tf       # noqa: E402


def ciclo_ejemplo() -> tuple[dict, list]:
    cols = [ct.describir("temp_camara", True), ct.describir("temp_referencia", False),
            ct.describir("pres_camara", False)]
    ciclo = {"id": 1, "numero_ciclo": 124, "serie": "SN260001", "modelo": "SPK-SAT 45V",
             "version_sw": "1.0.0-beta.10", "nombre_ciclo": "Instrumental 134", "tipo_ciclo": "solido",
             "temp_esterilizacion": 134.0, "tiempo_esterilizacion": 4, "numero_programa": 2,
             "fecha_inicio": "2026-12-02T10:00:00", "fecha_fin": "2026-12-02T10:30:00",
             "resultado": "COMPLETADO", "columnas_ticket": json.dumps(cols)}
    filas = [("PH", "00:00:00", 95.3, 93.8, 101.8), ("PV", "00:01:30", 88.1, 86.0, 15.2),
             ("PV", "00:06:40", 104.6, 101.9, 212.4), ("H", "00:12:10", 101.2, 97.4, 108.5),
             ("H", "00:15:10", 128.7, None, 253.9), ("S", "00:17:05", 134.3, 134.1, 306.8),
             ("S", "00:19:05", 134.6, 134.4, 309.1), ("E", "00:21:06", 134.4, 134.5, 307.9)]
    lecturas = [{"fase_codigo": f, "timestamp_rel": t, "valor_1": a, "valor_2": b, "valor_3": c}
                for f, t, a, b, c in filas]
    return ciclo, lecturas


def rasterizar(ruta_pdf: Path, ruta_png: Path, pagina: int = 0, escala: float = 2.0) -> None:
    doc = QPdfDocument()
    doc.load(str(ruta_pdf))
    tam = doc.pagePointSize(pagina)
    img = doc.render(pagina, QSize(int(tam.width() * escala), int(tam.height() * escala)))
    fondo = QImage(img.size(), QImage.Format.Format_RGB32)
    fondo.fill(QColor("white"))
    p = QPainter(fondo)
    p.drawImage(QPointF(0, 0), img)
    p.end()
    fondo.save(str(ruta_png))


def main() -> int:
    salida = Path(sys.argv[1]) if len(sys.argv) > 1 else (
        RAIZ / "docs" / "informes" / "tirilla_tres_sondas" / "capturas")
    salida.mkdir(parents=True, exist_ok=True)
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    app_qml._cargar_fuentes()
    ciclo, lecturas = ciclo_ejemplo()
    ticket = tf.format_ticket(ciclo, lecturas, tf.Presentacion())
    (salida / "ticket_ejemplo.txt").write_text(ticket, encoding="utf-8")

    # PDF de la UI (correo)
    from autoclave.ui_qml.exportacion import pdf_ciclo
    datos = {"empresa": "Especifika S.A.S.", "titulo": "Ciclo 124", "campos": [("Ciclo", "124")]}
    textos = {"fases": {}, "series": {}, "consignas": {}, "eje_tiempo": "min", "eje_temp": "C",
              "eje_pres": "kPa", "sin_grafica": "Sin gráfica", "ticket": "Ticket"}
    ruta_qt = salida / "pdf_ciclo_correo.pdf"
    pdf_ciclo.generar_pdf(str(ruta_qt), datos, ticket, {}, [], textos)
    rasterizar(ruta_qt, salida / "pdf_ciclo_correo.png")

    # PDF del paquete de liberación (sin Qt)
    ruta_lib = salida / "pdf_liberacion_ciclo.pdf"
    ruta_lib.write_bytes(pdf_liberacion.ciclo_pdf({"ciclo": ciclo, "grafica": [], "alarmas": [],
                                                   "ticket": ticket}))
    doc = QPdfDocument()
    doc.load(str(ruta_lib))
    rasterizar(ruta_lib, salida / "pdf_liberacion_ciclo_p1.png", pagina=0)
    rasterizar(ruta_lib, salida / "pdf_liberacion_ciclo.png", pagina=doc.pageCount() - 1)

    mono = pdf_ciclo._fuente_mono()
    fm = QFontMetrics(mono)
    glifos = {hex(c): fm.inFontUcs4(c) for c in (0x2502, 0x2500, 0x253C, 0x00B7)}
    resumen = {"plataforma": app.platformName(), "fuentes_faltantes": app_qml.fuentes_faltantes(),
               "fuente_mono_pdf_ciclo": mono.family(), "glifos_en_fuente_mono": glifos,
               "archivos": sorted(p.name for p in salida.iterdir())}
    (salida / "resumen.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=2),
                                         encoding="utf-8")
    print(json.dumps(resumen, ensure_ascii=False, indent=2))
    return 0 if not resumen["fuentes_faltantes"] and all(glifos.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
