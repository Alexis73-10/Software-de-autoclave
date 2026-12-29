# tools/generar_assets_arranque.py
#
# Genera los PNG de la ventana inicial del lanzador (ARV-01,
# src/autoclave/estacion/ventana_inicial.py), que dibuja con GDI+ y no puede usar
# ni el SVG del logo ni el gradiente QML. Se generan una vez y se versionan.
#
#   logo/logo-especifika-blanco.png     960 px de ancho, a partir del SVG
#   fondos/fondo-arranque-oscuro.png    1200 x 1920, el gradiente de IntroArranque.qml
#                                       en modo oscuro (Componentes/FondoGradiente.qml)
#
# Uso (desde la raíz del repo):
#   python tools/generar_assets_arranque.py
#   python tools/generar_assets_arranque.py --destino OTRA_CARPETA

import argparse
import os
from pathlib import Path

import numpy as np
from PIL import Image

ASSETS = Path(__file__).resolve().parents[1] / "src" / "autoclave" / "ui_qml" / "assets"
SVG_LOGO = ASSETS / "logo" / "logo-especifika-blanco.svg"

# Colores.fondoCieloNucleo, fondoAzulMedio y fondoReposoBorde en oscuro (Tema/Colores.qml)
OSCURO = ((0x1B, 0x33, 0x52), (0x0F, 0x1B, 0x2A), (0x07, 0x0B, 0x10))
POSICION_MEDIA = 0.55
CENTRO, RADIO = (0.50, 0.42), (0.70, 0.45)


def fondo_oscuro(ancho: int = 1200, alto: int = 1920) -> Image.Image:
    y, x = np.mgrid[0:alto, 0:ancho] + 0.5
    r = np.hypot((x / ancho - CENTRO[0]) / RADIO[0], (y / alto - CENTRO[1]) / RADIO[1])
    canales = [np.interp(r, (0, POSICION_MEDIA, 1), [c[i] for c in OSCURO]) for i in range(3)]
    return Image.fromarray(np.round(np.dstack(canales)).astype(np.uint8), "RGB")


def guardar_logo(destino: Path, ancho: int = 960) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    svg = QSvgRenderer(str(SVG_LOGO))
    caja = svg.viewBoxF()
    img = QImage(ancho, round(ancho * caja.height() / caja.width()), QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    svg.render(p, QRectF(img.rect()))
    p.end()
    if not img.save(str(destino)):
        raise OSError(f"No se pudo escribir {destino}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Genera los PNG de la ventana inicial")
    parser.add_argument("--destino", type=Path, default=ASSETS)
    args = parser.parse_args(argv)
    for sub in ("fondos", "logo"):
        (args.destino / sub).mkdir(parents=True, exist_ok=True)
    fondo_oscuro().save(args.destino / "fondos" / "fondo-arranque-oscuro.png", optimize=True)
    guardar_logo(args.destino / "logo" / "logo-especifika-blanco.png")
    print(f"PNG generados en {args.destino}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
