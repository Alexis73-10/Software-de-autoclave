# ui_qml/exportacion/pdf_listado.py
#
# RAC-03/RAC-04 (8-dic, pedidos de Cristian Cubides): PDF A4 de un listado
# (bitácora enviada por correo e informe de fallos del equipo). Encabezado
# como el del PDF de un ciclo (empresa, título y líneas de contexto) y una o
# varias tablas (pdf_ciclo.dibujar_tabla). Textos ya armados por
# domain/informes_correo.py; aquí solo se dibuja. Mismo escritor y fuentes que
# pdf_ciclo.py: necesita un QGuiApplication, no el hilo de la GUI.

from autoclave.ui_qml.exportacion.pdf_ciclo import (_SECUNDARIO, Documento, _envolver, _mm,
                                                    dibujar_tabla)


def generar_pdf_listado(ruta, documento: dict) -> None:
    """documento: {"empresa", "titulo", "lineas": [str], "secciones": [{
    "titulo", "columnas", "proporciones", "filas", "mono" (índices, opcional),
    "vacio" (opcional)}]}."""
    with Documento(ruta, documento.get("titulo", "")) as doc:
        l = doc.l
        fm = l.fuente(8)
        y = fm.ascent()
        for i, linea in enumerate(_envolver(l, documento.get("empresa", "") or "", l.ancho)):
            if i:
                y += fm.height()
            l.texto(0, y, linea, _SECUNDARIO)
        fm = l.fuente(16, negrita=True)
        y += _mm(3) + fm.ascent()
        l.texto(0, y, documento.get("titulo", ""))
        y += fm.descent() + _mm(3)
        fm = l.fuente(9)
        for linea in documento.get("lineas") or []:
            l.texto(0, y + fm.ascent(), str(linea), _SECUNDARIO, ancho=l.ancho)
            y += fm.height()
        y += _mm(4)
        for seccion in documento.get("secciones") or []:
            y = dibujar_tabla(doc, y, seccion.get("titulo", ""), seccion.get("columnas") or [],
                              seccion.get("filas") or [], seccion["proporciones"],
                              mono=frozenset(seccion.get("mono") or ()),
                              vacio=seccion.get("vacio", "")) + _mm(6)
