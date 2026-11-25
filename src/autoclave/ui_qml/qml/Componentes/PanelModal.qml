import QtQuick
import Tema
import Autoclave.I18n

// PROVISIONAL (sin diseño del diseñador): panel modal sobre la pantalla que lo
// contiene. Fondo oscurecido (tocarlo cierra), tarjeta centrada con título,
// contenido y botón de cierre. Lo usan PanelNotificaciones y PanelEquipo.
Item {
    id: raiz
    Accessible.role: Accessible.Dialog
    Accessible.name: raiz.titulo
    anchors.fill: parent
    visible: false
    z: 100

    property string titulo: ""
    property string textoCerrar: ""
    property real altoTarjeta: Escala.px(1300)
    // Tanda horizontal (9-nov): en el lienzo horizontal (1920x1200) la tarjeta
    // no ocupa todo el ancho (como máximo este valor) y usa más alto (margen
    // de 48 arriba y abajo en vez de 96). En vertical, como siempre.
    property real anchoRecuadroHorizontal: Escala.px(1500)
    default property alias contenido: zona.data

    // Transición (movimiento, 31-oct): la tarjeta tocada se expande hasta el
    // panel (ElementoCompartido); sin tarjeta de origen, solo un fundido.
    property bool _cerrando: false
    property bool _abriendo: false
    // visible puesto a true sin abrir() (p. ej. en pruebas): se muestra completa
    onVisibleChanged: if (visible && !_abriendo && !_cerrando && compartido.progreso === 0) compartido.abrir(null)
    function abrir() {
        if (visible && !_cerrando) return
        _cerrando = false
        _abriendo = true
        visible = true
        compartido.abrir(Movimiento.tomarOrigen())
        _abriendo = false
    }
    function cerrar() {
        if (!visible || _cerrando) return
        _cerrando = true
        compartido.cerrar()
    }

    Rectangle {
        anchors.fill: parent
        color: Colores.velo
        opacity: compartido.opacidadFondo
        Accessible.role: Accessible.Button
        Accessible.name: I18n.t("accesible.panel_modal_fondo_cerrar", I18n.lang)
        MouseArea { anchors.fill: parent; anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height)); enabled: !raiz._cerrando; onClicked: raiz.cerrar() }
    }

    ElementoCompartido {
        id: compartido
        anchors.fill: parent
        destino: tarjeta
        radioOrigen: Escala.px(26)
        radioDestino: Escala.px(28)
        onCerrado: { raiz.visible = false; raiz._cerrando = false }
    }

    Rectangle {
        id: tarjeta
        width: Escala.horizontal ? Math.min(parent.width - Escala.px(96), raiz.anchoRecuadroHorizontal)
                                 : parent.width - Escala.px(96)
        height: Math.min(raiz.altoTarjeta, parent.height - Escala.px(Escala.horizontal ? 96 : 192))
        anchors.centerIn: parent
        radius: Escala.px(28)
        color: Colores.fondoTarjeta
        opacity: compartido.opacidadContenido
        MouseArea { anchors.fill: parent }   // no dejar pasar el toque al fondo

        Text {
            id: titulo
            x: Escala.px(48); y: Escala.px(40)
            text: raiz.titulo
            color: Colores.textoPrimario
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoBold
            font.pixelSize: Escala.fuente(Tipografia.tituloPantallaTam)
        }
        Rectangle {
            id: linea
            x: Escala.px(48); y: titulo.y + titulo.height + Escala.px(20)
            width: tarjeta.width - Escala.px(96); height: Escala.px(2)
            color: Colores.bordeDivisor
        }

        Item {
            id: zona
            x: Escala.px(48)
            anchors.top: linea.bottom
            anchors.topMargin: Escala.px(16)
            anchors.bottom: botonCerrar.top
            anchors.bottomMargin: Escala.px(24)
            width: tarjeta.width - Escala.px(96)
            clip: true
        }

        // T21 (FC-10): 360 de diseño o lo que pida el texto, sin pasar del ancho
        // útil de la tarjeta; solo si aun así no cabe, la letra baja
        // (HorizontalFit) hasta Escala.fuenteMinima. Nunca se recorta (D8-5.4).
        TextMetrics {
            id: medidaCerrar
            font: textoCerrarBoton.font
            text: raiz.textoCerrar
        }
        Rectangle {
            id: botonCerrar
            objectName: "botonCerrarPanel"
            Accessible.role: Accessible.Button
            Accessible.name: raiz.textoCerrar !== "" ? raiz.textoCerrar : I18n.t("acciones.cerrar", I18n.lang)
            width: Math.min(Math.max(Escala.px(360), medidaCerrar.advanceWidth + Escala.px(48)),
                            tarjeta.width - Escala.px(96))
            height: Escala.px(88)
            radius: Escala.px(6)
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: Escala.px(40)
            color: Colores.accionPrimario
            Text {
                id: textoCerrarBoton
                anchors.centerIn: parent
                width: parent.width - Escala.px(32)
                horizontalAlignment: Text.AlignHCenter
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Escala.fuenteMinima
                text: raiz.textoCerrar
                color: Colores.textoSobreAccion
                font.family: Tipografia.familia
                font.weight: Tipografia.pesoSemiBold
                font.pixelSize: Escala.fuente(Tipografia.botonEtiquetaTam)
            }
            MouseArea { anchors.fill: parent; anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height)); onClicked: raiz.cerrar() }
        }
    }
}
