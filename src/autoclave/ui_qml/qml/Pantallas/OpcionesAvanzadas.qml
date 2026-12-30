pragma ComponentBehavior: Bound
import QtQuick
import Tema
import "../Componentes"
import Autoclave.I18n

// OPCIONES › Opciones avanzadas (C9, tanda 9, D9-10). Contenedor con dos
// partes:
//   - Manejo de ciclos (técnico e ingeniero, solo fuera de ciclo);
//   - Reasignación de entradas y salidas (R8 de la tanda 8): solo el ingeniero
//     (`puedeReasignar`); el técnico no ve el selector ni la reasignación;
//   - Composición de módulos E/S (CMP-13): solo el ingeniero, junto a la reasignación;
//   - Cierre de fabricación (modo fábrica, Etapa 5): solo con el equipo en
//     FÁBRICA y sesión de ingeniero (`cierreFabrica`, lo calcula Opciones.qml
//     con UiBridge.modoFabrica);
//   - Actualizar software (ACT, 2-dic): solo el ingeniero, desde la USB.
// `segmento` entra en el historial de OPCIONES (D8-4.1, _propiedadesSubnivel).
// DISEÑO PROVISIONAL sin mockup.
Item {
    id: raiz
    objectName: "opcionesAvanzadas"

    property QtObject teclado: null
    property bool puedeReasignar: false
    property string motivoManejo: ""
    property bool borrarFabrica: false            // modo fábrica: FÁBRICA + ingeniero
    property bool cierreFabrica: false            // modo fábrica, Etapa 5: FÁBRICA + ingeniero
    property string segmento: "manejo"            // "manejo" | "reasignacion" | "composicion" | "actualizacion" | "cierre"
    readonly property string segmentoVisible: !puedeReasignar ? "manejo"
                                              : (segmento === "cierre" && !cierreFabrica ? "manejo" : segmento)
    readonly property var _segmentos: [{ valor: "manejo", texto: "manejo_ciclos.segmento_manejo" },
                                       { valor: "reasignacion", texto: "manejo_ciclos.segmento_reasignacion" },
                                       { valor: "composicion", texto: "manejo_ciclos.segmento_composicion" },
                                       { valor: "actualizacion", texto: "manejo_ciclos.segmento_actualizacion" }]
                                      .concat(cierreFabrica ? [{ valor: "cierre", texto: "manejo_ciclos.segmento_cierre_fabrica" }] : [])
    readonly property bool cambiosPendientes: reasignacion.item?.cambiosPendientes ?? false

    // Cambiar de parte con cambios sin guardar en la reasignación pide confirmar
    property string _pendiente: ""
    function elegirSegmento(valor) {
        if (valor === segmentoVisible)
            return
        if (cambiosPendientes) {
            _pendiente = valor
            dialogoCambiar.abrir()
        } else {
            segmento = valor
        }
    }

    Rectangle {
        anchors.fill: parent
        color: Colores.fondoTarjeta
    }

    // Selector propio (dos líneas si el nombre no cabe; SelectorSegmentos no ajusta)
    Row {
        id: selector
        objectName: "selectorOpcionesAvanzadas"
        visible: raiz.puedeReasignar
        width: parent.width
        height: visible ? Escala.px(96) : 0
        Repeater {
            model: raiz._segmentos
            delegate: Rectangle {
                id: seg
                required property var modelData
                readonly property bool activo: modelData.valor === raiz.segmentoVisible
                objectName: "segmentoAvanzadas_" + modelData.valor
                Accessible.role: Accessible.PageTab
                Accessible.name: I18n.t(seg.modelData.texto, I18n.lang)
                width: selector.width / raiz._segmentos.length
                height: selector.height
                radius: Escala.px(8)
                color: activo ? Colores.accionPrimario : Colores.fondoTarjeta
                border.width: activo ? 0 : Escala.px(1)
                border.color: Colores.bordeCampo
                // Si el nombre no cabe en una línea se parte en el último espacio:
                // así «Reasignación E/S» nunca queda «…E/» + «S» (Qt corta tras
                // «/»). Antes se unía con U+2060, que Montserrat no trae: en
                // Windows caía a otra fuente con más interlineado y desbordaba (U10b).
                TextMetrics {
                    id: medidaSeg
                    font: textoSeg.font
                    text: I18n.t(seg.modelData.texto, I18n.lang)
                }
                Text {
                    id: textoSeg
                    anchors.fill: parent
                    anchors.margins: Escala.px(8)
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    wrapMode: Text.WordWrap
                    text: {
                        const t = medidaSeg.text
                        const i = t.lastIndexOf(" ")
                        return (medidaSeg.advanceWidth <= width || i < 0)
                               ? t : t.slice(0, i) + "\n" + t.slice(i + 1)
                    }
                    color: seg.activo ? Colores.textoSobreAccion : Colores.textoPrimario
                    font.family: Tipografia.familia
                    font.pixelSize: Escala.fuente(Tipografia.botonEtiquetaTam)
                    font.weight: seg.activo ? Tipografia.pesoBold : Tipografia.pesoSemiBold
                }
                MouseArea { anchors.fill: parent; anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height)); onClicked: raiz.elegirSegmento(seg.modelData.valor) }
            }
        }
    }

    Item {
        id: area
        anchors.top: selector.bottom
        anchors.topMargin: raiz.puedeReasignar ? Escala.px(20) : 0
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom

        Loader {
            id: manejo
            objectName: "cargadorManejoCiclos"
            active: raiz.segmentoVisible === "manejo"
            anchors.fill: parent
            sourceComponent: OpcionesManejoCiclos {
                teclado: raiz.teclado
                motivo: raiz.motivoManejo
                borrarFabrica: raiz.borrarFabrica
            }
        }

        // Solo el ingeniero: el Loader ni siquiera se activa para el técnico
        Loader {
            id: reasignacion
            objectName: "cargadorReasignacion"
            active: raiz.puedeReasignar && raiz.segmentoVisible === "reasignacion"
            anchors.fill: parent
            sourceComponent: OpcionesReasignacion {
                teclado: raiz.teclado
            }
        }

        // CMP-13: Composición de módulos; mismo control de visibilidad que la
        // reasignación (solo el ingeniero: el Loader no se activa para el técnico)
        Loader {
            id: composicion
            objectName: "cargadorComposicion"
            active: raiz.puedeReasignar && raiz.segmentoVisible === "composicion"
            anchors.fill: parent
            sourceComponent: OpcionesComposicion {
                teclado: raiz.teclado
            }
        }

        // ACT (2-dic): solo el ingeniero
        Loader {
            id: actualizacion
            objectName: "cargadorActualizacion"
            active: raiz.puedeReasignar && raiz.segmentoVisible === "actualizacion"
            anchors.fill: parent
            sourceComponent: OpcionesActualizacion {
                teclado: raiz.teclado
            }
        }

        // Modo fábrica, Etapa 5: solo FÁBRICA + ingeniero
        Loader {
            id: cierre
            objectName: "cargadorCierreFabrica"
            active: raiz.puedeReasignar && raiz.cierreFabrica && raiz.segmentoVisible === "cierre"
            anchors.fill: parent
            sourceComponent: OpcionesCierreFabrica {
                teclado: raiz.teclado
            }
        }
    }

    DialogoConfirmacion {
        id: dialogoCambiar
        objectName: "dialogoCambiarAvanzadas"
        mensaje: I18n.t("opciones.cambiar_seccion_pregunta", I18n.lang)
        textoConfirmar: I18n.t("opciones.cambiar_seccion_confirmar", I18n.lang)
        textoCancelar: I18n.t("acciones.cancelar", I18n.lang)
        onConfirmado: { cerrar(); raiz.segmento = raiz._pendiente; raiz._pendiente = "" }
        onDescartado: raiz._pendiente = ""
    }
}
