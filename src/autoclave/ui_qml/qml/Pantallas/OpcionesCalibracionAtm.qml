pragma ComponentBehavior: Bound
import QtQuick
import Tema
import Autoclave.Controllers
import "../Componentes"
import Autoclave.I18n
import Autoclave.Unidades

// OPCIONES › Mantenimiento › Calibración de presión atmosférica (O2f, tanda 6;
// mockup 10 de docs/mockups/tanda6/APROBADO.md). Lista de condiciones con ✓,
// barra de progreso (mm:ss de 02:00 y número de muestras), promedio,
// dispersión y valor anterior con fecha, recuadro de criterios y aviso de
// cancelación. Durante la medición solo Cancelar está activo; Atrás, Inicio y
// el cajón los bloquea Opciones.qml con `bloqueada`.
// La medición y la validación las hace el backend; aquí solo se muestran.
// La presión de calibración va en kPa absolutos (dato de calibración, regla 5);
// la temperatura de la condición, por Unidades.
Item {
    id: raiz
    objectName: "opcionesCalibracionAtm"

    property bool edicionPermitida: false
    readonly property bool bloqueada: control.midiendo || control.porConfirmar
                                      || control.bloqueaNavegacion

    CalibracionAtmController {
        id: control
        objectName: "calibracionAtmController"
    }
    readonly property alias controlador: control
    Component.onCompleted: control.activar()
    Component.onDestruction: control.desactivar()

    // FASE 6: la orden va asíncrona; el botón dice «Procesando…» /
    // «Verificando…» mientras su clave está en vuelo y todos quedan inactivos.
    // El resultado (datos y mensaje) lo fija el controlador; aquí solo se
    // actúa con 'confirmada'.
    function textoBoton(clave, normal) {
        if (!control.operacionEnCurso)
            return normal
        const e = control.estadoDe(clave)
        return e === "verificando" ? I18n.t("operacion.verificando", I18n.lang)
             : e === "enviando" ? I18n.t("operacion.procesando", I18n.lang) : normal
    }
    Connections {
        target: control
        function onOperacionResuelta(clave, estado, mensaje) {
            if (estado === "confirmada" && clave === "atm_confirm")
                dialogoConfirmar.cerrar()
        }
    }

    function textoCondicion(c) {
        if (c === "temp_baja")
            return I18n.t("calibracion_atm.cond_temp_baja", I18n.lang,
                          { temp: Unidades.temp(control.criterios.temp_max, Unidades.version) })
        return I18n.t("calibracion_atm.cond_" + c, I18n.lang)
    }

    component Dato: Item {
        id: dato
        property string rotulo: ""
        property string valor: ""
        width: parent ? parent.width : 0
        height: Escala.px(80)
        Text {
            anchors.left: parent.left; anchors.leftMargin: Escala.px(12)
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width * 0.5
            // D8-5.4: sin recorte; dos líneas o letra menor dentro de la fila
            height: parent.height; verticalAlignment: Text.AlignVCenter
            wrapMode: Text.Wrap
            fontSizeMode: Text.Fit; minimumPixelSize: Escala.fuenteMinima
            text: dato.rotulo
            color: Colores.textoSecundario
            font.family: Tipografia.familia
            font.pixelSize: Escala.fuente(26)
        }
        Text {
            anchors.right: parent.right; anchors.rightMargin: Escala.px(12)
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width * 0.48
            horizontalAlignment: Text.AlignRight
            // D8-5.4: sin recorte; dos líneas o letra menor dentro de la fila
            height: parent.height; verticalAlignment: Text.AlignVCenter
            wrapMode: Text.Wrap
            fontSizeMode: Text.Fit; minimumPixelSize: Escala.fuenteMinima
            text: dato.valor
            color: Colores.textoPrimario
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoBold
            font.pixelSize: Escala.fuente(28)
        }
        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Colores.bordeDivisor }
    }

    component Boton: Rectangle {
        id: boton
        property string texto: ""
        property bool habilitado: true
        property color fondo: Colores.accionPrimario
        signal pulsado()
        Accessible.role: Accessible.Button
        Accessible.name: boton.texto
        height: Escala.px(96)
        radius: Escala.px(12)
        color: fondo
        opacity: habilitado ? 1.0 : 0.4
        Text {
            anchors.centerIn: parent
            width: parent.width - Escala.px(24)
            horizontalAlignment: Text.AlignHCenter
            fontSizeMode: Text.HorizontalFit; minimumPixelSize: Escala.fuenteMinima
            text: boton.texto
            // horizontal: sobre un relleno que no es el de acción primaria, el
            // tono de la tarjeta (blanco en claro, como antes; oscuro en el
            // tema oscuro, donde el blanco no contrasta con naranja, verde o rojo)
            color: Escala.horizontal && !Qt.colorEqual(boton.fondo, Colores.accionPrimario)
                   ? Colores.fondoTarjeta : Colores.textoSobreAccion
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoSemiBold
            font.pixelSize: Escala.fuente(28)
        }
        MouseArea { anchors.fill: parent; anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height)); enabled: boton.habilitado; onClicked: boton.pulsado() }
    }

    Flickable {
        anchors.fill: parent
        contentHeight: columna.height + Escala.px(40)
        clip: true
        interactive: contentHeight > height

        Column {
            id: columna
            width: parent.width
            spacing: Escala.px(10)

            Rectangle {
                objectName: "mensajeCalibracionAtm"
                Accessible.role: Accessible.Button
                Accessible.name: textoMensaje.text
                visible: control.mensaje !== ""
                width: parent.width
                height: visible ? textoMensaje.implicitHeight + Escala.px(32) : 0
                radius: Escala.px(12)
                color: control.mensaje === "calibracion_atm.impreso" ? Colores.accionFondoTenue
                                                                     : Colores.peligroFondo
                Text {
                    id: textoMensaje
                    anchors.fill: parent; anchors.margins: Escala.px(16)
                    verticalAlignment: Text.AlignVCenter
                    wrapMode: Text.WordWrap
                    text: control.mensaje !== "" ? I18n.t(control.mensaje, I18n.lang) : ""
                    color: control.mensaje === "calibracion_atm.impreso" ? Colores.accionPrimarioTexto
                                                                         : Colores.peligroTexto
                    font.family: Tipografia.familia
                    font.pixelSize: Escala.fuente(22)
                }
                MouseArea { anchors.fill: parent; anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height)); onClicked: control.limpiarMensaje() }
            }

            Text {
                width: parent.width
                text: I18n.t("calibracion_atm.titulo", I18n.lang)
                color: Colores.textoPrimario
                font.family: Tipografia.familia
                font.weight: Tipografia.pesoBold
                font.pixelSize: Escala.fuente(32)
            }
            Text {
                width: parent.width
                wrapMode: Text.WordWrap
                text: I18n.t("calibracion_atm.guia", I18n.lang)
                color: Colores.textoSecundario
                font.family: Tipografia.familia
                font.pixelSize: Escala.fuente(22)
            }

            // Horizontal: condiciones y progreso a la izquierda; datos,
            // resultado, criterios y acciones a la derecha (en vertical, uno debajo de otro con el
            // mismo espacio que daba la columna única)
            Grid {
                id: rejillaCalibracion
                width: parent.width
                columns: Escala.horizontal ? 2 : 1
                rowSpacing: Escala.px(10)
                columnSpacing: Escala.px(40)
                readonly property real anchoBloque: Escala.horizontal ? (width - columnSpacing) / 2 : width
            Column {
                id: bloqueCondiciones
                width: rejillaCalibracion.anchoBloque
                spacing: Escala.px(10)
            // ── condiciones ───────────────────────────────────────────
            Repeater {
                model: control.listaCondiciones
                delegate: Item {
                    id: fila
                    required property string modelData
                    readonly property bool cumple: control.condiciones[modelData] === true
                    objectName: "condicion_" + modelData
                    width: bloqueCondiciones.width
                    height: Escala.px(64)
                    Rectangle {
                        id: marca
                        anchors.verticalCenter: parent.verticalCenter
                        width: Escala.px(44); height: width; radius: width / 2
                        color: fila.cumple ? Colores.menuVerde : Colores.peligroFondo
                        // ✓ dibujado (la fuente no tiene el glifo y IconoColor no
                        // se dibuja offscreen)
                        Item {
                            visible: fila.cumple
                            anchors.centerIn: parent
                            width: Escala.px(24); height: width
                            Rectangle {
                                x: Escala.px(1); y: Escala.px(12)
                                width: Escala.px(11); height: Escala.px(4); radius: height / 2
                                rotation: 45; color: Colores.textoSobreAccion
                            }
                            Rectangle {
                                x: Escala.px(6); y: Escala.px(9)
                                width: Escala.px(19); height: Escala.px(4); radius: height / 2
                                rotation: -50; color: Colores.textoSobreAccion
                            }
                        }
                        Text {
                            visible: !fila.cumple
                            anchors.centerIn: parent
                            text: "!"
                            color: Colores.peligroTexto
                            font.family: Tipografia.familia
                            font.weight: Tipografia.pesoBold
                            font.pixelSize: Escala.fuente(28)
                        }
                    }
                    Text {
                        anchors.left: marca.right; anchors.leftMargin: Escala.px(16)
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        fontSizeMode: Text.HorizontalFit; minimumPixelSize: Escala.fuenteMinima
                        text: raiz.textoCondicion(fila.modelData)
                        color: Colores.textoPrimario
                        font.family: Tipografia.familia
                        font.pixelSize: Escala.fuente(26)
                    }
                }
            }

            // ── progreso ──────────────────────────────────────────────
            Item {
                width: parent.width
                height: Escala.px(56)
                Text {
                    objectName: "tiempoCalibracionAtm"
                    anchors.left: parent.left
                    anchors.bottom: parent.bottom
                    text: control.tiempoTexto
                    color: Colores.textoPrimario
                    font.family: Tipografia.familia
                    font.weight: Tipografia.pesoBold
                    font.pixelSize: Escala.fuente(30)
                }
                Text {
                    objectName: "muestrasCalibracionAtm"
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    text: I18n.t("calibracion_atm.muestras", I18n.lang,
                                 { n: control.muestras, total: control.muestrasTotal })
                    color: Colores.textoSecundario
                    font.family: Tipografia.familia
                    font.pixelSize: Escala.fuente(24)
                }
            }
            Rectangle {
                objectName: "barraProgresoCalibracionAtm"
                width: parent.width
                height: Escala.px(24)
                radius: height / 2
                color: Colores.fondoSutil
                Rectangle {
                    width: parent.width * Math.min(1, control.muestras / Math.max(1, control.muestrasTotal))
                    height: parent.height
                    radius: parent.radius
                    color: Colores.accionPrimario
                }
            }
            }
            Column {
                id: bloqueProgreso
                width: rejillaCalibracion.anchoBloque
                spacing: Escala.px(10)

            Dato { rotulo: I18n.t("calibracion_atm.promedio", I18n.lang); valor: control.promedio }
            Dato { rotulo: I18n.t("calibracion_atm.dispersion", I18n.lang); valor: control.dispersion }
            Dato {
                objectName: "valorAnteriorCalibracionAtm"
                rotulo: I18n.t("calibracion_atm.anterior", I18n.lang)
                valor: control.referenciaFecha !== ""
                       ? control.referencia + " · " + control.referenciaFecha
                       : control.referencia
            }

            // ── resultado ─────────────────────────────────────────────
            Text {
                objectName: "resultadoCalibracionAtm"
                visible: control.estado !== "" && control.estado !== "inactiva"
                         && control.estado !== "midiendo"
                width: parent.width
                wrapMode: Text.WordWrap
                text: control.estado === "ok" ? I18n.t("calibracion_atm.res_ok", I18n.lang)
                      : control.estado === "por_confirmar" ? I18n.t("calibracion_atm.res_por_confirmar", I18n.lang,
                                                                    { dif: control.criterios.diferencia_confirmar })
                      : control.motivo !== "" && I18n.existe("calibracion_atm.motivo_" + control.motivo, I18n.lang)
                        ? I18n.t("calibracion_atm.res_" + control.estado, I18n.lang,
                                 { motivo: I18n.t("calibracion_atm.motivo_" + control.motivo, I18n.lang) })
                      : ""
                color: control.estado === "ok" ? Colores.menuVerdeTexto
                       : control.estado === "por_confirmar" ? Colores.advertenciaTexto : Colores.peligroTexto
                font.family: Tipografia.familia
                font.weight: Tipografia.pesoSemiBold
                font.pixelSize: Escala.fuente(24)
            }

            // ── criterios ─────────────────────────────────────────────
            Rectangle {
                objectName: "criteriosCalibracionAtm"
                width: parent.width
                height: textoCriterios.implicitHeight + Escala.px(32)
                radius: Escala.px(12)
                color: Colores.advertenciaFondo
                Text {
                    id: textoCriterios
                    anchors.fill: parent; anchors.margins: Escala.px(16)
                    wrapMode: Text.WordWrap
                    text: I18n.t("calibracion_atm.criterios", I18n.lang, {
                                     min: control.criterios.promedio_min, max: control.criterios.promedio_max,
                                     disp: control.criterios.dispersion_max,
                                     dif: control.criterios.diferencia_confirmar })
                    color: Colores.advertenciaTexto
                    font.family: Tipografia.familia
                    font.pixelSize: Escala.fuente(21)
                }
            }

            // ── acciones ──────────────────────────────────────────────
            Row {
                width: parent.width
                spacing: Escala.px(16)
                visible: !control.porConfirmar
                Boton {
                    objectName: "botonIniciarCalibracionAtm"
                    width: (parent.width - parent.spacing) / 2
                    texto: raiz.textoBoton("atm_start", I18n.t("calibracion_atm.iniciar", I18n.lang))
                    habilitado: raiz.edicionPermitida && !control.midiendo && control.condicionesCumplidas
                                && !control.operacionEnCurso
                    onPulsado: control.iniciar()
                }
                Boton {
                    objectName: "botonCancelarCalibracionAtm"
                    width: (parent.width - parent.spacing) / 2
                    texto: raiz.textoBoton("atm_cancel", I18n.t("acciones.cancelar", I18n.lang))
                    fondo: Colores.peligroTexto
                    habilitado: control.midiendo && !control.operacionEnCurso
                    onPulsado: control.cancelar()
                }
            }
            Row {
                width: parent.width
                spacing: Escala.px(16)
                visible: control.porConfirmar
                Boton {
                    objectName: "botonConfirmarCalibracionAtm"
                    width: (parent.width - parent.spacing) / 2
                    texto: raiz.textoBoton("atm_confirm", I18n.t("calibracion_atm.confirmar", I18n.lang))
                    habilitado: !control.operacionEnCurso
                    onPulsado: dialogoConfirmar.abrir()
                }
                Boton {
                    objectName: "botonDescartarCalibracionAtm"
                    width: (parent.width - parent.spacing) / 2
                    texto: raiz.textoBoton("atm_discard", I18n.t("calibracion_atm.descartar", I18n.lang))
                    fondo: Colores.textoSecundario
                    habilitado: !control.operacionEnCurso
                    onPulsado: control.descartar()
                }
            }
            }
            }
        }
    }

    DialogoConfirmacion {
        id: dialogoConfirmar
        objectName: "dialogoConfirmarCalibracionAtm"
        mensaje: I18n.t("calibracion_atm.confirmar_pregunta", I18n.lang,
                        { nuevo: control.promedio, anterior: control.referencia })
        textoConfirmar: I18n.t("calibracion_atm.confirmar", I18n.lang)
        textoCancelar: I18n.t("acciones.cancelar", I18n.lang)
        onConfirmado: { cerrar(); control.confirmar() }
    }
}
