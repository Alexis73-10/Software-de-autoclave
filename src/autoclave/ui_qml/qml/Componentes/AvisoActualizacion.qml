import QtQuick
import Tema
import Autoclave.I18n

// ASI (9-dic): aviso de la actualización silenciosa en las dos pantallas,
// sobre todo (z 1900, debajo de la franja de modo fábrica). Solo dibuja lo
// que publica /status.actualizacion (UiBridge.actualizacion):
//   preparando  barra de avance «Preparando la actualización… No retire la USB»
//   lista       «El equipo se reiniciará en N s para aplicar los cambios» y
//               el botón «Reiniciar ahora» (sin cancelar: decisión de
//               Cristian Cubides, 8-dic)
//   reiniciando «Reiniciando el equipo…»
// Con el aviso visible el velo toma los toques: nada debajo se puede tocar.
// Textos sin recorte (D8-5.4).
Item {
    id: raiz
    objectName: "avisoActualizacion"
    property var estado: ({})
    property QtObject comandosSistema: null
    readonly property string fase: estado && estado.fase ? estado.fase : "inactiva"
    readonly property bool activo: fase === "preparando" || fase === "lista" || fase === "reiniciando"

    visible: activo
    Accessible.role: Accessible.AlertMessage
    Accessible.name: textoAviso.text

    Rectangle {
        anchors.fill: parent
        color: Colores.velo
        MouseArea { anchors.fill: parent }   // bloquea los toques de debajo
    }

    Rectangle {
        id: tarjeta
        anchors.centerIn: parent
        width: Math.min(parent.width - Escala.px(80), Escala.px(820))
        height: columna.implicitHeight + Escala.px(64)
        radius: Escala.px(18)
        color: Colores.fondoTarjeta

        Column {
            id: columna
            x: Escala.px(32); y: Escala.px(32)
            width: parent.width - Escala.px(64)
            spacing: Escala.px(22)

            Text {
                objectName: "tituloAvisoActualizacion"
                width: parent.width
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                text: I18n.t("actualizacion.aviso_titulo", I18n.lang,
                             { version: raiz.estado && raiz.estado.version ? raiz.estado.version : "" })
                color: Colores.textoPrimario
                font.family: Tipografia.familia
                font.weight: Tipografia.pesoBold
                font.pixelSize: Escala.fuente(28)
            }
            Text {
                id: textoAviso
                objectName: "textoAvisoActualizacion"
                width: parent.width
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                text: raiz.fase === "lista"
                      ? I18n.t("actualizacion.aviso_reinicio", I18n.lang,
                               { segundos: Math.max(0, raiz.estado.segundos) })
                      : raiz.fase === "reiniciando"
                        ? I18n.t("actualizacion.aviso_reiniciando", I18n.lang)
                        : I18n.t("actualizacion.aviso_preparando", I18n.lang,
                                 { porcentaje: Math.round(100 * (raiz.estado.progreso || 0)) })
                color: Colores.textoSecundario
                font.family: Tipografia.familia
                font.pixelSize: Escala.fuente(24)
            }
            // barra de avance
            Rectangle {
                objectName: "barraAvisoActualizacion"
                visible: raiz.fase === "preparando"
                width: parent.width
                height: visible ? Escala.px(22) : 0
                radius: height / 2
                color: Colores.fondoPista
                Rectangle {
                    width: parent.width * Math.max(0, Math.min(1, raiz.estado.progreso || 0))
                    height: parent.height
                    radius: parent.radius
                    color: Colores.progresoInicio
                }
            }
            Rectangle {
                id: botonReiniciar
                objectName: "botonReiniciarAhoraActualizacion"
                visible: raiz.fase === "lista"
                anchors.horizontalCenter: parent.horizontalCenter
                width: Escala.px(320); height: visible ? Escala.px(84) : 0
                radius: Escala.px(12)
                color: Colores.accionPrimario
                Accessible.role: Accessible.Button
                Accessible.name: I18n.t("actualizacion.reiniciar_ahora", I18n.lang)
                Text {
                    anchors.fill: parent; anchors.margins: Escala.px(8)
                    horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: Escala.fuenteMinima
                    text: I18n.t("actualizacion.reiniciar_ahora", I18n.lang)
                    color: Colores.textoSobreAccion
                    font.family: Tipografia.familia
                    font.weight: Tipografia.pesoSemiBold
                    font.pixelSize: Escala.fuente(26)
                }
                MouseArea {
                    anchors.fill: parent
                    enabled: raiz.comandosSistema !== null
                    onClicked: raiz.comandosSistema.reiniciarActualizacion()
                }
            }
        }
    }
}
