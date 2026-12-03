pragma ComponentBehavior: Bound
import QtQuick
import Tema
import Autoclave.Controllers
import "../Componentes"
import Autoclave.I18n

// OPCIONES > Opciones avanzadas > Composición de módulos (CMP-13). Sigue el
// patrón de la Reasignación de E/S (OpcionesReasignacion.qml): tarjetas,
// bandas de mensaje, botones y reautenticación con la contraseña del usuario.
//
// Muestra, por esclavo ID, la composición vigente (la confirmada y guardada)
// frente a la detectada por el módulo principal, la capacidad por grupo (DI,
// DO, RTD, AI) frente a lo que necesita el perfil, y el motivo por el que no
// se puede confirmar. Confirmar guarda la detectada, deja todas las salidas
// sin verificar (CMP-14) y reinicia el control. El backend es la autoridad:
// la UI solo refleja y muestra el motivo de un rechazo. Una función en un
// puerto que la nueva composición no tiene deja el equipo bloqueado
// (CONFIGURACION_INVALIDA) hasta reasignarla a mano.
Item {
    id: raiz
    objectName: "opcionesComposicion"

    property QtObject teclado: null            // PanelTeclado de la ventana
    readonly property alias controlador: control

    Rectangle {
        anchors.fill: parent
        color: Colores.fondoTarjeta
    }

    ComposicionController {
        id: control
        objectName: "composicionController"
    }
    Component.onCompleted: control.cargar()

    // Con el control reiniciándose se vuelve a consultar hasta que responda
    Timer {
        interval: 2000
        repeat: true
        running: raiz.visible && control.reiniciando
        onTriggered: control.cargar()
    }

    readonly property bool _ocupado: control.operacionEnCurso
    readonly property string _textoOperacion: {
        if (!control.operacionEnCurso)
            return ""
        return control.estadoDe("confirmar") === "verificando" ? "operacion.verificando" : "operacion.procesando"
    }

    function nombre(clave) { return clave ? I18n.t(clave, I18n.lang) : "" }

    // ------------------------------------------------------------ componentes
    component Boton: Rectangle {
        id: boton
        property string texto: ""
        property color relleno: Colores.accionPrimario
        property bool habilitado: true
        signal pulsado()
        radius: Escala.px(10)
        color: relleno
        opacity: habilitado ? 1.0 : 0.4
        Text {
            anchors.centerIn: parent
            width: parent.width - Escala.px(16)
            horizontalAlignment: Text.AlignHCenter
            fontSizeMode: Text.HorizontalFit; minimumPixelSize: Escala.fuenteMinima
            text: boton.texto
            color: Escala.horizontal && !Qt.colorEqual(boton.relleno, Colores.accionPrimario)
                   ? Colores.fondoTarjeta : Colores.textoSobreAccion
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoSemiBold
            font.pixelSize: Escala.fuente(21)
        }
        MouseArea {
            anchors.fill: parent
            anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height))
            enabled: boton.habilitado
            onClicked: boton.pulsado()
        }
    }

    // Banda de aviso (misma que la de Reasignación)
    component Banda: Rectangle {
        id: banda
        property string texto: ""
        property bool peligro: false
        width: parent ? parent.width : 0
        height: visible ? textoBanda.implicitHeight + Escala.px(28) : 0
        radius: Escala.px(12)
        color: peligro ? Colores.peligroFondo : Colores.advertenciaFondo
        Text {
            id: textoBanda
            anchors.left: parent.left; anchors.right: parent.right
            anchors.margins: Escala.px(14)
            anchors.verticalCenter: parent.verticalCenter
            wrapMode: Text.WordWrap
            text: banda.texto
            color: banda.peligro ? Colores.peligroTexto : Colores.advertenciaTexto
            font.family: Tipografia.familia
            font.pixelSize: Escala.fuente(20)
        }
    }

    component Encabezado: Text {
        property real fraccion: 0.25
        width: parent ? parent.width * fraccion : 0
        height: Escala.px(40)
        verticalAlignment: Text.AlignVCenter
        fontSizeMode: Text.HorizontalFit; minimumPixelSize: Escala.fuenteMinima
        color: Colores.textoGuia
        font.family: Tipografia.familia
        font.weight: Tipografia.pesoSemiBold
        font.pixelSize: Escala.fuente(19)
    }

    // ------------------------------------------------------------------ cuerpo
    Flickable {
        id: cuerpo
        objectName: "cuerpoComposicion"
        anchors.top: parent.top
        anchors.bottom: acciones.top; anchors.bottomMargin: Escala.px(12)
        width: parent.width
        contentHeight: columna.implicitHeight
        boundsBehavior: Flickable.StopAtBounds
        clip: true

        Column {
            id: columna
            width: cuerpo.width
            spacing: Escala.px(10)

            Text {
                width: parent.width
                text: I18n.t("composicion.subtitulo", I18n.lang)
                color: Colores.textoPrimario
                font.family: Tipografia.familia
                font.weight: Tipografia.pesoBold
                font.pixelSize: Escala.fuente(28)
                fontSizeMode: Text.HorizontalFit; minimumPixelSize: Escala.fuenteMinima
            }
            // Instrucción del fabricante, antes de detectar
            Banda {
                objectName: "instruccionComposicion"
                texto: I18n.t("composicion.instruccion", I18n.lang)
            }

            // Motivos y avisos
            Banda {
                objectName: "bandaComposicion_cargando"
                visible: control.cargando && !control.cargado && control.mensaje === ""
                texto: I18n.t("opciones.cargando", I18n.lang)
            }
            Banda {
                objectName: "bandaComposicion_motivo"
                visible: control.cargado && !control.editable && control.motivo !== ""
                texto: raiz.nombre(control.motivo)
            }
            Banda {
                objectName: "bandaComposicion_vigente"
                visible: control.errorVigente
                peligro: true
                texto: I18n.t("composicion.err_vigente", I18n.lang)
            }
            Banda {
                objectName: "bandaComposicion_rechazo"
                visible: control.cargado && control.textoRechazo !== ""
                peligro: true
                texto: raiz.nombre(control.textoRechazo)
            }
            Banda {
                objectName: "bandaComposicion_puertos"
                visible: control.puertosInexistentes.length > 0
                peligro: true
                texto: I18n.t("composicion.puertos_inexistentes", I18n.lang,
                              { funciones: control.puertosInexistentes.map(f => f.i18n ? raiz.nombre(f.i18n) : f.funcion).join(", ") })
            }
            Banda {
                objectName: "bandaComposicion_mensaje"
                visible: control.mensaje !== ""
                peligro: control.mensaje.indexOf(".err_") >= 0
                texto: raiz.nombre(control.mensaje)
                MouseArea {
                    anchors.fill: parent
                    onClicked: control.limpiarMensaje()
                }
            }
            Banda {
                objectName: "bandaComposicion_operacion"
                visible: control.operacionEnCurso
                texto: raiz.nombre(raiz._textoOperacion)
            }

            // Módulo principal
            Text {
                objectName: "principalComposicion"
                width: parent.width
                visible: control.hayVigente || control.hayDetectada
                wrapMode: Text.WordWrap
                text: I18n.t("composicion.principal", I18n.lang,
                             { vigente: control.principalVigente || "—", detectado: control.principalDetectado || "—" })
                color: Colores.textoPrimario
                font.family: Tipografia.familia
                font.pixelSize: Escala.fuente(21)
            }

            // Tabla por esclavo ID: vigente frente a detectada
            Row {
                id: encabezadoTabla
                width: parent.width
                Encabezado { fraccion: 0.12; text: I18n.t("composicion.col_id", I18n.lang) }
                Encabezado { fraccion: 0.44; text: I18n.t("composicion.col_vigente", I18n.lang) }
                Encabezado { fraccion: 0.44; text: I18n.t("composicion.col_detectada", I18n.lang) }
            }
            Text {
                objectName: "sinModulosComposicion"
                visible: control.cargado && control.filas.length === 0
                width: parent.width
                wrapMode: Text.WordWrap
                text: I18n.t("composicion.sin_modulos", I18n.lang)
                color: Colores.textoSecundario
                font.family: Tipografia.familia
                font.pixelSize: Escala.fuente(20)
            }
            Repeater {
                model: control.filas
                delegate: Rectangle {
                    id: fila
                    required property var modelData
                    objectName: "filaComposicion_" + modelData.id
                    width: columna.width
                    height: Math.max(Escala.px(76), celdaVigente.implicitHeight, celdaDetectada.implicitHeight) + Escala.px(16)
                    radius: Escala.px(12)
                    color: modelData.difiere ? Colores.advertenciaFondo : Colores.fondoTarjeta
                    border.width: Escala.px(1)
                    border.color: modelData.difiere ? Colores.advertencia : Colores.bordeDivisor
                    Text {
                        x: Escala.px(16)
                        width: parent.width * 0.12 - Escala.px(16)
                        anchors.verticalCenter: parent.verticalCenter
                        text: I18n.t("composicion.col_id", I18n.lang) + " " + fila.modelData.id
                        color: Colores.textoPrimario
                        font.family: Tipografia.familia
                        font.weight: Tipografia.pesoSemiBold
                        font.pixelSize: Escala.fuente(21)
                        font.features: { "tnum": 1 }
                    }
                    Column {
                        id: celdaVigente
                        x: parent.width * 0.12
                        width: parent.width * 0.44 - Escala.px(8)
                        anchors.verticalCenter: parent.verticalCenter
                        Text {
                            width: parent.width
                            text: fila.modelData.vigente !== "" ? fila.modelData.vigente : "—"
                            fontSizeMode: Text.HorizontalFit; minimumPixelSize: Escala.fuenteMinima
                            color: Colores.textoPrimario
                            font.family: Tipografia.familia
                            font.weight: Tipografia.pesoBold
                            font.pixelSize: Escala.fuente(21)
                        }
                        Text {
                            width: parent.width
                            wrapMode: Text.WordWrap
                            text: fila.modelData.descVigente
                            visible: text !== ""
                            color: Colores.textoSecundario
                            font.family: Tipografia.familia
                            font.pixelSize: Escala.fuente(17)
                        }
                    }
                    Column {
                        id: celdaDetectada
                        objectName: "detectada_" + fila.modelData.id
                        x: parent.width * 0.56
                        width: parent.width * 0.44 - Escala.px(16)
                        anchors.verticalCenter: parent.verticalCenter
                        Text {
                            objectName: "modeloDetectado_" + fila.modelData.id
                            width: parent.width
                            text: fila.modelData.detectado !== "" ? fila.modelData.detectado : "—"
                            fontSizeMode: Text.HorizontalFit; minimumPixelSize: Escala.fuenteMinima
                            // un modelo fuera del catálogo se marca en rojo
                            color: fila.modelData.fueraCatalogo ? Colores.peligroTexto : Colores.textoPrimario
                            font.family: Tipografia.familia
                            font.weight: Tipografia.pesoBold
                            font.pixelSize: Escala.fuente(21)
                        }
                        Text {
                            width: parent.width
                            wrapMode: Text.WordWrap
                            text: fila.modelData.fueraCatalogo ? I18n.t("composicion.fuera_catalogo", I18n.lang)
                                                               : fila.modelData.descDetectada
                            visible: text !== ""
                            color: fila.modelData.fueraCatalogo ? Colores.peligroTexto : Colores.textoSecundario
                            font.family: Tipografia.familia
                            font.pixelSize: Escala.fuente(17)
                        }
                    }
                }
            }

            // Capacidad por grupo frente a lo que necesita el perfil
            Text {
                width: parent.width
                topPadding: Escala.px(8)
                text: I18n.t("composicion.capacidad_titulo", I18n.lang)
                color: Colores.textoPrimario
                font.family: Tipografia.familia
                font.weight: Tipografia.pesoSemiBold
                font.pixelSize: Escala.fuente(22)
            }
            Row {
                width: parent.width
                Encabezado { fraccion: 0.16; text: I18n.t("composicion.col_grupo", I18n.lang) }
                Encabezado { fraccion: 0.28; text: I18n.t("composicion.col_vigente", I18n.lang) }
                Encabezado { fraccion: 0.28; text: I18n.t("composicion.col_detectada", I18n.lang) }
                Encabezado { fraccion: 0.28; text: I18n.t("composicion.col_necesidad", I18n.lang) }
            }
            Repeater {
                model: control.capacidad
                delegate: Rectangle {
                    id: filaCap
                    required property var modelData
                    objectName: "capacidad_" + modelData.grupo
                    width: columna.width
                    height: Escala.px(56)
                    radius: Escala.px(10)
                    color: modelData.falta ? Colores.peligroFondo : Colores.fondoTarjeta
                    border.width: Escala.px(1)
                    border.color: modelData.falta ? Colores.peligroTexto : Colores.bordeDivisor
                    Row {
                        anchors.fill: parent
                        anchors.leftMargin: Escala.px(16)
                        readonly property real util: width - Escala.px(16)
                        Repeater {
                            model: [
                                { f: 0.16, t: filaCap.modelData.rotulo, negrita: true },
                                { f: 0.28, t: filaCap.modelData.vigente < 0 ? "—" : "" + filaCap.modelData.vigente },
                                { f: 0.28, t: filaCap.modelData.detectada < 0 ? "—" : "" + filaCap.modelData.detectada },
                                { f: 0.28, t: filaCap.modelData.necesidad < 0 ? "—" : "" + filaCap.modelData.necesidad }
                            ]
                            delegate: Text {
                                id: celdaCap
                                required property var modelData
                                width: (parent ? parent.util : 0) * modelData.f
                                height: filaCap.height
                                verticalAlignment: Text.AlignVCenter
                                text: modelData.t
                                color: filaCap.modelData.falta && modelData.f === 0.28 ? Colores.peligroTexto : Colores.textoPrimario
                                font.family: Tipografia.familia
                                font.weight: modelData.negrita === true ? Tipografia.pesoBold : Tipografia.pesoRegular
                                font.pixelSize: Escala.fuente(21)
                                font.features: { "tnum": 1 }
                            }
                        }
                    }
                }
            }
            Text {
                objectName: "confirmadoPorComposicion"
                visible: control.hayVigente && control.confirmadoPor !== ""
                width: parent.width
                wrapMode: Text.WordWrap
                text: I18n.t(control.vigenteMigrada ? "composicion.vigente_migrada" : "composicion.vigente_por", I18n.lang,
                             { quien: control.confirmadoPor })
                color: Colores.textoSecundario
                font.family: Tipografia.familia
                font.pixelSize: Escala.fuente(18)
            }
        }
    }

    // ---------------------------------------------------------------- acciones
    Row {
        id: acciones
        anchors.bottom: parent.bottom
        width: parent.width
        height: Escala.px(84)
        spacing: Escala.px(12)
        readonly property real ancho: (width - spacing) / 2
        Boton {
            objectName: "botonActualizarComposicion"
            width: acciones.ancho; height: parent.height
            relleno: Colores.textoSecundario
            habilitado: !raiz._ocupado && !control.cargando
            texto: I18n.t("composicion.actualizar", I18n.lang)
            onPulsado: control.cargar()
        }
        Boton {
            objectName: "botonConfirmarComposicion"
            width: acciones.ancho; height: parent.height
            relleno: Colores.peligroTexto
            habilitado: control.puedeConfirmar && !raiz._ocupado
            texto: I18n.t("composicion.confirmar", I18n.lang)
            onPulsado: { control.cargar(); dialogoConfirmar.abrir() }   // datos al día antes de confirmar
        }
    }

    // --------------------------------------------------------- confirmaciones
    // Todas las salidas quedan sin verificar (CMP-14) y el control se reinicia;
    // luego, la contraseña (reautenticación, como Reasignación)
    function _textoConfirmar() {
        let t = I18n.t("composicion.modal_titulo", I18n.lang) + "\n\n"
              + I18n.t("composicion.modal_texto", I18n.lang)
        if (control.puertosInexistentes.length > 0)
            t += "\n\n" + I18n.t("composicion.puertos_inexistentes", I18n.lang,
                                 { funciones: control.puertosInexistentes.map(f => f.i18n ? raiz.nombre(f.i18n) : f.funcion).join(", ") })
        return t
    }
    DialogoConfirmacion {
        id: dialogoConfirmar
        objectName: "dialogoConfirmarComposicion"
        mensaje: raiz._textoConfirmar()
        textoConfirmar: I18n.t("composicion.modal_continuar", I18n.lang)
        textoCancelar: I18n.t("acciones.cancelar", I18n.lang)
        colorConfirmar: Colores.peligroTexto
        onConfirmado: { cerrar(); raiz._pedirClave(clave => control.confirmar(clave)) }
    }

    // Modo acción (TEC-ACC-04, PRB-T22-01): la contraseña se envía una sola
    // vez al Confirmar; en vivo, cada tecla era un intento fallido
    function _pedirClave(alConfirmar) {
        if (!raiz.teclado) return
        raiz.teclado.abrirAlfanumericoAccion(I18n.t("composicion.clave_titulo", I18n.lang, { usuario: control.usuario }),
                                             "", 64, true, alConfirmar)
    }
}
