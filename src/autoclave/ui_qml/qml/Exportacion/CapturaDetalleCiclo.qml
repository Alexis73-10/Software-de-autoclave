import QtQuick
import Tema
import "../Componentes"
import Autoclave.I18n

// RAC-01 (8-dic, pedido de Cristian Cubides): página del PDF del correo que
// copia la vista del ciclo en el Historial del Menú Principal. La dibuja el
// rol `Autoclave.exe --rol captura-detalle` (exportacion/captura_detalle.py)
// en la plataforma offscreen y la guarda como imagen: la misma tarjeta de la
// ventana flotante (título y línea divisoria) con el mismo DetalleCiclo, en
// tema claro y lienzo vertical. Sin velo ni botones de la ventana (Volver,
// Enviar, Imprimir, cerrar): no se pueden tocar en un PDF.
// Medidas en px del mockup (VentanaFlotante.qml y Historial de MenuPrincipal.qml).
Window {
    id: raiz
    objectName: "capturaDetalleCiclo"

    // px reales por px del mockup (más que 1 para que la imagen no se vea
    // pixelada al imprimir el PDF)
    property real escala: 1.5
    property string titulo: ""
    property var datos: ({})

    function m(v) { return v * escala }
    function fuente(v) { return Math.max(1, Math.round(m(v))) }

    // tarjeta de la ventana flotante en vertical: 1196 - 2 × 34 de ancho
    width: Math.round(m(1128))
    height: Math.round(m(1330))
    color: Colores.fondoTarjeta
    visible: true

    Text {
        id: textoTitulo
        objectName: "tituloCaptura"
        x: raiz.m(48)
        width: parent.width - 2 * x
        y: raiz.m(78) - baselineOffset
        fontSizeMode: Text.HorizontalFit; minimumPixelSize: Escala.fuenteMinima
        text: raiz.titulo
        color: Colores.textoPrimario
        font.family: Tipografia.familia
        font.weight: Tipografia.pesoBold
        font.pixelSize: raiz.fuente(32)
    }

    Rectangle {
        id: linea
        x: raiz.m(48); y: raiz.m(124)
        width: parent.width - 2 * x; height: raiz.m(2)
        color: Colores.bordeDivisor
    }

    DetalleCiclo {
        objectName: "detalleCaptura"
        x: raiz.m(48)
        width: parent.width - 2 * x
        anchors.top: linea.bottom
        anchors.topMargin: raiz.m(24)
        anchors.bottom: parent.bottom
        anchors.bottomMargin: raiz.m(36)
        escala: raiz.escala
        readonly property var d: raiz.datos || ({})
        fecha: d.fecha ?? "—"
        hora: d.hora ?? "—"
        programa: d.programa ?? "—"
        programaNombre: d.programa_nombre ?? "—"
        resultadoTexto: d.resultado ? I18n.t("menu.resultado_" + String(d.resultado).toLowerCase(), I18n.lang) : "—"
        resultadoDetalle: d.resultado_detalle ?? ""
        // mismos colores que MenuPrincipal.colorDeResultado
        colorResultado: d.resultado === "COMPLETADO" ? Colores.menuVerdeTexto
                      : d.resultado === "FALLO" ? Colores.peligroTexto
                      : d.resultado === "CANCELADO" ? Colores.advertenciaTexto
                      : Colores.textoPrimario
        noConforme: d.no_conforme === true
        operador: d.operador ?? "—"
        datosGrafica: d.grafica ?? ({ t_min: [], temp_camara: [], temp_ref: [], pres_camara: [] })
        fasesGrafica: d.fases ?? []
        terminacionGrafica: d.terminacion ?? ({})      // MFG (1.1)
        graficaDisponible: d.grafica_disponible === true
        carga: d.carga ?? ({})
    }
}
