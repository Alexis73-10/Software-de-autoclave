pragma ComponentBehavior: Bound
import QtQuick
import Tema
import Autoclave.Controllers
import "../Componentes"
import Autoclave.I18n

// ASI (9-dic): lista solo los paquetes firmados Autoclave_Actualizacion_<versión>.zip
// (sin Setup); aceptada, la barra y la cuenta regresiva las muestra
// Componentes/AvisoActualizacion.qml en las dos pantallas.
// OPCIONES › Opciones avanzadas › Actualizar software (ACT, 2-dic). Solo la
// carga Opciones avanzadas con sesión de ingeniero; el backend es la
// autoridad (rol, ciclo, modo prueba, suma y versión del instalador).
// Lista los instaladores Autoclave_Setup_<versión>.exe de la raíz de cada USB
// (con su suma en SHA256SUMS.txt). Actualizar: confirmación modal y luego la
// contraseña con `abrirAlfanumericoAccion` (TEC-ACC: el callback envía al
// backend). Si el backend acepta, el software se cierra solo y se abre el
// instalador. Textos sin recorte (D8-5.4). DISEÑO PROVISIONAL sin mockup.
Item {
    id: raiz
    objectName: "opcionesActualizacion"

    property QtObject teclado: null
    property var _elegido: null

    ActualizacionController {
        id: control
        objectName: "actualizacionController"
    }
    readonly property alias controlador: control
    Component.onCompleted: control.cargar()

    function pedirClave() {
        const c = raiz._elegido
        if (!c)
            return
        raiz.teclado?.abrirAlfanumericoAccion(
            I18n.t("actualizacion.clave_titulo", I18n.lang), "", 64, true,
            function (texto) { control.iniciar(c.unidad, c.archivo, texto) })
    }

    component Titulo: Text {
        width: parent ? parent.width : 0
        wrapMode: Text.WordWrap
        color: Colores.textoPrimario
        font.family: Tipografia.familia
        font.weight: Tipografia.pesoBold
        font.pixelSize: Escala.fuente(26)
    }
    component Parrafo: Text {
        width: parent ? parent.width : 0
        wrapMode: Text.WordWrap
        color: Colores.textoSecundario
        font.family: Tipografia.familia
        font.pixelSize: Escala.fuente(22)
    }

    Rectangle {
        anchors.fill: parent
        color: Colores.fondoTarjeta
    }

    Flickable {
        objectName: "listaActualizacion"
        anchors.fill: parent
        contentHeight: columna.height + Escala.px(40)
        clip: true
        interactive: contentHeight > height

        Column {
            id: columna
            width: parent.width
            spacing: Escala.px(14)

            Parrafo {
                objectName: "explicacionActualizacion"
                text: I18n.t("actualizacion.explicacion", I18n.lang)
                color: Colores.textoPrimario
            }
            Titulo {
                objectName: "versionInstaladaActualizacion"
                visible: control.instalada !== ""
                text: I18n.t("actualizacion.instalada", I18n.lang, { version: control.instalada })
            }

            Rectangle {
                objectName: "mensajeActualizacion"
                Accessible.role: Accessible.Button
                Accessible.name: textoMensaje.text
                visible: control.mensaje !== ""
                width: parent.width
                height: visible ? textoMensaje.implicitHeight + Escala.px(28) : 0
                radius: Escala.px(12)
                color: Colores.peligroFondo
                Text {
                    id: textoMensaje
                    x: Escala.px(14); width: parent.width - Escala.px(28)
                    anchors.verticalCenter: parent.verticalCenter
                    wrapMode: Text.WordWrap
                    text: control.mensaje !== "" ? I18n.t(control.mensaje, I18n.lang) : ""
                    color: Colores.peligroTexto
                    font.family: Tipografia.familia
                    font.pixelSize: Escala.fuente(22)
                }
                MouseArea { anchors.fill: parent; onClicked: control.limpiarMensaje() }
            }

            // Preparando (copia y suma) y, aceptada, el aviso de cierre
            Rectangle {
                objectName: "avanceActualizacion"
                visible: control.enviando || control.aceptada !== ""
                width: parent.width
                height: visible ? textoAvance.implicitHeight + Escala.px(32) : 0
                radius: Escala.px(14)
                color: Colores.accionFondoTenue
                Text {
                    id: textoAvance
                    x: Escala.px(16); width: parent.width - Escala.px(32)
                    anchors.verticalCenter: parent.verticalCenter
                    wrapMode: Text.WordWrap
                    text: control.aceptada !== ""
                          ? I18n.t("actualizacion.cerrando", I18n.lang, { version: control.aceptada })
                          : I18n.t("actualizacion.preparando", I18n.lang)
                    color: Colores.accionPrimarioTexto
                    font.family: Tipografia.familia
                    font.weight: Tipografia.pesoSemiBold
                    font.pixelSize: Escala.fuente(24)
                }
            }

            // SAF-01: con la cámara no segura el backend rechaza la actualización
            Parrafo {
                objectName: "camaraNoSeguraActualizacion"
                visible: control.camaraNoSegura !== ""
                text: control.camaraNoSegura !== ""
                      ? I18n.t("actualizacion.camara_no_segura", I18n.lang, { detalle: control.camaraNoSegura }) : ""
                color: Colores.peligroTexto
            }
            Parrafo {
                objectName: "noDisponibleActualizacion"
                visible: control.noDisponible !== ""
                text: control.noDisponible !== "" ? I18n.t(control.noDisponible, I18n.lang) : ""
                color: Colores.advertenciaTexto
            }

            // ── USB ───────────────────────────────────────────────────
            Rectangle {
                objectName: "usbActualizacion"
                width: parent.width
                height: Math.max(Escala.px(100), textoUsb.implicitHeight + Escala.px(28))
                radius: Escala.px(14)
                color: control.hayUsb ? Colores.accionFondoTenue : Colores.advertenciaFondo
                Text {
                    id: textoUsb
                    anchors.left: parent.left; anchors.leftMargin: Escala.px(20)
                    anchors.right: botonBuscar.left; anchors.rightMargin: Escala.px(12)
                    anchors.verticalCenter: parent.verticalCenter
                    wrapMode: Text.WordWrap
                    text: !control.hayUsb ? I18n.t("actualizacion.usb_no_detectada", I18n.lang)
                          : (control.candidatos.length === 0
                             ? I18n.t(control.soloSetups ? "actualizacion.solo_setups"
                                                         : "actualizacion.sin_instaladores", I18n.lang)
                             : I18n.t("actualizacion.elegir", I18n.lang))
                    color: control.hayUsb ? Colores.accionPrimarioTexto : Colores.advertenciaTexto
                    font.family: Tipografia.familia
                    font.weight: Tipografia.pesoSemiBold
                    font.pixelSize: Escala.fuente(23)
                }
                Rectangle {
                    id: botonBuscar
                    objectName: "botonBuscarActualizacion"
                    Accessible.role: Accessible.Button
                    Accessible.name: I18n.t("actualizacion.buscar", I18n.lang)
                    anchors.right: parent.right; anchors.rightMargin: Escala.px(14)
                    anchors.verticalCenter: parent.verticalCenter
                    width: Escala.px(200); height: Escala.px(72)
                    radius: Escala.px(10)
                    color: Colores.fondoTarjeta
                    border.width: Escala.px(1); border.color: Colores.bordeCampo
                    opacity: control.enviando ? 0.4 : 1.0
                    Text {
                        anchors.fill: parent; anchors.margins: Escala.px(6)
                        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                        fontSizeMode: Text.HorizontalFit
                        minimumPixelSize: Escala.fuenteMinima
                        text: I18n.t("actualizacion.buscar", I18n.lang)
                        color: Colores.accionPrimarioTexto
                        font.family: Tipografia.familia
                        font.weight: Tipografia.pesoSemiBold
                        font.pixelSize: Escala.fuente(22)
                    }
                    MouseArea { anchors.fill: parent; enabled: !control.enviando; onClicked: control.cargar() }
                }
            }

            // ── instaladores encontrados ──────────────────────────────
            Repeater {
                model: control.candidatos
                delegate: Rectangle {
                    id: fila
                    required property var modelData
                    readonly property bool habilitado: modelData.instalable && control.noDisponible === ""
                                                       && control.camaraNoSegura === ""
                                                       && !control.enviando && control.aceptada === ""
                                                       && raiz.teclado !== null
                    objectName: "candidatoActualizacion_" + modelData.version
                    width: columna.width
                    height: Math.max(Escala.px(110), datosFila.implicitHeight + Escala.px(28))
                    radius: Escala.px(14)
                    color: Colores.fondoTarjeta
                    border.width: Escala.px(1); border.color: Colores.bordeCampo
                    Column {
                        id: datosFila
                        anchors.left: parent.left; anchors.leftMargin: Escala.px(20)
                        anchors.right: botonFila.left; anchors.rightMargin: Escala.px(12)
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Escala.px(4)
                        Text {
                            width: parent.width
                            wrapMode: Text.WordWrap
                            text: I18n.t("actualizacion.version", I18n.lang, { version: fila.modelData.version })
                                  + "  ·  " + I18n.t(fila.modelData.estado, I18n.lang)
                            color: Colores.textoPrimario
                            font.family: Tipografia.familia
                            font.weight: Tipografia.pesoSemiBold
                            font.pixelSize: Escala.fuente(24)
                        }
                        Text {
                            width: parent.width
                            wrapMode: Text.WrapAnywhere
                            text: fila.modelData.unidad + fila.modelData.archivo
                                  + (fila.modelData.tamano !== "" ? "  (" + fila.modelData.tamano + ")" : "")
                            color: Colores.textoGuia
                            font.family: Tipografia.familia
                            font.pixelSize: Escala.fuente(19)
                        }
                        Text {
                            visible: fila.modelData.motivo !== ""
                            width: parent.width
                            wrapMode: Text.WordWrap
                            text: fila.modelData.motivo !== "" ? I18n.t(fila.modelData.motivo, I18n.lang) : ""
                            color: Colores.peligroTexto
                            font.family: Tipografia.familia
                            font.pixelSize: Escala.fuente(21)
                        }
                    }
                    Rectangle {
                        id: botonFila
                        objectName: "botonActualizar_" + fila.modelData.version
                        anchors.right: parent.right; anchors.rightMargin: Escala.px(14)
                        anchors.verticalCenter: parent.verticalCenter
                        width: Escala.px(220); height: Escala.px(80)
                        radius: Escala.px(12)
                        color: Colores.accionPrimario
                        opacity: fila.habilitado ? 1.0 : 0.4
                        Text {
                            anchors.fill: parent; anchors.margins: Escala.px(8)
                            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                            fontSizeMode: Text.HorizontalFit
                            minimumPixelSize: Escala.fuenteMinima
                            text: I18n.t("actualizacion.actualizar", I18n.lang)
                            color: Colores.textoSobreAccion
                            font.family: Tipografia.familia
                            font.weight: Tipografia.pesoSemiBold
                            font.pixelSize: Escala.fuente(24)
                        }
                        MouseArea {
                            Accessible.role: Accessible.Button
                            Accessible.name: I18n.t("actualizacion.actualizar", I18n.lang) + " " + fila.modelData.version
                            anchors.fill: parent
                            enabled: fila.habilitado
                            onClicked: { raiz._elegido = fila.modelData; modalConfirmar.abrir() }
                        }
                    }
                }
            }
        }
    }

    ModalConfirmacion {
        id: modalConfirmar
        objectName: "modalConfirmarActualizacion"
        titulo: I18n.t("actualizacion.confirmar_titulo", I18n.lang,
                       { version: raiz._elegido ? raiz._elegido.version : "" })
        cuerpo: I18n.t("actualizacion.confirmar_cuerpo", I18n.lang)
        nota: I18n.t("actualizacion.confirmar_nota", I18n.lang)
        textoVolver: I18n.t("acciones.cancelar", I18n.lang)
        textoAccion: I18n.t("actualizacion.confirmar_accion", I18n.lang)
        onAceptado: raiz.pedirClave()
    }
}
