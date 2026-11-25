pragma ComponentBehavior: Bound
import QtQuick
import Tema
import Autoclave.Controllers
import "../Componentes"
import Autoclave.I18n

// OPCIONES › Mantenimiento (M1, tanda 3). Diseño PROVISIONAL (sin diseño
// final): próximo vencimiento ("VENCIDO" si pasó), último mantenimiento, ciclos
// restantes y "Registrar mantenimiento realizado" con el tipo. Solo informa:
// un mantenimiento vencido nunca impide un ciclo. Intervalos (B3, tanda 4):
// por defecto 365 días y 1000 ciclos, contados desde la instalación; vence por
// lo que ocurra primero. Se editan aquí (días y ciclos; 0 = no aplica) con el
// teclado numérico, solo técnico/ingeniero, por PUT /maintenance/config.
Item {
    id: raiz
    objectName: "opcionesMantenimiento"

    property bool edicionPermitida: false      // estado y rol (OpcionesController)
    property QtObject teclado: null            // PanelTeclado de la ventana
    property string tipoElegido: "preventivo"
    // intervalos pendientes de guardar (-1 = sin cambio respecto del backend)
    property int diasNuevo: -1
    property int ciclosNuevo: -1
    readonly property int diasMostrado: diasNuevo >= 0 ? diasNuevo : control.intervaloDias
    readonly property int ciclosMostrado: ciclosNuevo >= 0 ? ciclosNuevo : control.intervaloCiclos
    readonly property bool intervalosModificados:
        (diasNuevo >= 0 && diasNuevo !== control.intervaloDias)
        || (ciclosNuevo >= 0 && ciclosNuevo !== control.intervaloCiclos)

    MantenimientoController {
        id: control
        objectName: "mantenimientoController"
        // AJUSTES 2026-11-02 (paso 2, fase 4): los intervalos se guardan sin
        // bloquear. Aceptados, ya no hay nada pendiente de editar; rechazados,
        // lo escrito se conserva para reintentar (la pantalla muestra lo
        // confirmado por el backend y el motivo).
        onCambioResuelto: (clave, ok, mensaje) => {
            if (clave === "intervalos" && ok) {
                if (raiz.diasNuevo === control.intervaloDias) raiz.diasNuevo = -1
                if (raiz.ciclosNuevo === control.intervaloCiclos) raiz.ciclosNuevo = -1
            }
        }
    }

    // O2f (tanda 6): subpantalla de calibración atmosférica. Mientras mide,
    // `navegacionBloqueada` deja activo solo Cancelar (Opciones.qml lo aplica).
    property string vista: ""          // "" = principal, "calibracion_atm"
    // MENOR-8 (FASE 6): también con una impresión en vuelo (como mucho su
    // plazo, 15 s): salir y volver crearía otra instancia que imprimiría otra vez
    readonly property bool navegacionBloqueada: (vista === "calibracion_atm"
                                                 && (calibracionAtm.itemActivo?.bloqueada ?? false))
                                                || impresiones.bloqueaNavegacion
    // Atrás: de la calibración vuelve a Mantenimiento (no durante la medición)
    function retroceder() {
        if (vista === "")
            return false
        if (!navegacionBloqueada)
            vista = ""
        return true
    }
    CalibracionAtmController {
        id: impresiones
        objectName: "impresionesMantenimiento"
    }
    // FASE 6: el mensaje (impreso / error / sin confirmar) lo fija el
    // controlador al resolverse la impresión; no hace falta Connections aquí
    readonly property alias controlador: control
    Component.onCompleted: control.cargar()

    component Dato: Item {
        id: dato
        property string rotulo: ""
        property string valor: ""
        property color tinta: Colores.textoPrimario
        width: parent ? parent.width : 0
        height: Escala.px(92)
        Text {
            anchors.left: parent.left; anchors.leftMargin: Escala.px(12)
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width * 0.55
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
            width: parent.width * 0.4
            horizontalAlignment: Text.AlignRight
            // D8-5.4: sin recorte; dos líneas o letra menor dentro de la fila
            height: parent.height; verticalAlignment: Text.AlignVCenter
            wrapMode: Text.Wrap
            fontSizeMode: Text.Fit; minimumPixelSize: Escala.fuenteMinima
            text: dato.valor
            color: dato.tinta
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoBold
            font.pixelSize: Escala.fuente(30)
        }
        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Colores.bordeDivisor }
    }

    // Fila editable de un intervalo: toque -> teclado numérico (0 = no aplica)
    component CampoIntervalo: Rectangle {
        id: campo
        property string clave: ""
        property string rotulo: ""
        property string unidad: ""
        property int valor: -1
        property int maximo: 0
        signal elegido(int v)
        readonly property bool habilitado: raiz.edicionPermitida && raiz.teclado !== null
        width: parent ? parent.width : 0
        height: Escala.px(92)
        radius: Escala.px(12)
        color: Colores.fondoSutil
        opacity: habilitado ? 1.0 : 0.5
        Text {
            anchors.left: parent.left; anchors.leftMargin: Escala.px(16)
            anchors.verticalCenter: parent.verticalCenter
            text: campo.rotulo
            color: Colores.textoSecundario
            font.family: Tipografia.familia
            font.pixelSize: Escala.fuente(26)
        }
        Text {
            objectName: "valorIntervalo_" + campo.clave
            anchors.right: parent.right; anchors.rightMargin: Escala.px(16)
            anchors.verticalCenter: parent.verticalCenter
            text: campo.valor < 0 ? "—"
                  : campo.valor === 0 ? I18n.t("opciones.mant_no_aplica", I18n.lang)
                  : campo.valor + " " + campo.unidad
            color: Colores.textoPrimario
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoBold
            font.pixelSize: Escala.fuente(30)
        }
        MouseArea {
            Accessible.role: Accessible.Button
            Accessible.name: campo.rotulo
            anchors.fill: parent
            anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height))   // tanda responsive: zona táctil mínima
            enabled: campo.habilitado
            onClicked: raiz.teclado.abrirNumerico(
                campo.rotulo, campo.unidad, campo.valor < 0 ? 0 : campo.valor,
                0, campo.maximo, 0,
                (v) => campo.elegido(Math.round(Number(v))))
        }
    }

    Rectangle {
        id: bandaError
        objectName: "errorMantenimiento"
        Accessible.role: Accessible.Button
        Accessible.name: I18n.t("acciones.cerrar", I18n.lang)
        visible: control.mensaje !== ""
        anchors.top: parent.top
        width: parent.width
        height: visible ? Escala.px(72) : 0
        radius: Escala.px(12)
        color: Colores.peligroFondo
        Text {
            anchors.fill: parent; anchors.margins: Escala.px(16)
            verticalAlignment: Text.AlignVCenter
            wrapMode: Text.WordWrap
            // un cambio revertido lleva su motivo dentro de opciones.cambio_revertido
            text: control.mensaje === "" ? ""
                  : control.mensajeRevertido
                    ? I18n.t("opciones.cambio_revertido", I18n.lang,
                             { motivo: I18n.t(control.mensaje, I18n.lang) })
                    : I18n.t(control.mensaje, I18n.lang)
            color: Colores.peligroTexto
            font.family: Tipografia.familia
            font.pixelSize: Escala.fuente(22)
        }
        MouseArea { anchors.fill: parent; anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height)); onClicked: control.limpiarMensaje() }
    }

    // Movimiento (31-oct): el botón Calibrar se expande hasta la subpantalla de
    // calibración y vuelve a él; Mantenimiento y la calibración se funden
    ElementoCompartido {
        id: compartidoCalibracion
        objectName: "elementoCompartidoCalibracion"
        anchors.fill: parent
        destino: areaVistaCalibracion
        colorOrigen: Colores.fondoSutil
        radioOrigen: Escala.px(12)
        radioDestino: 0
    }
    Item {
        id: areaVistaCalibracion
        anchors.fill: parent
    }
    onVistaChanged: {
        if (vista === "calibracion_atm")
            compartidoCalibracion.abrir(Movimiento.tomarOrigen())
        else
            compartidoCalibracion.cerrar()
    }

    CargadorSeccion {
        id: calibracionAtm
        objectName: "cargadorCalibracionAtm"
        seleccionada: raiz.vista === "calibracion_atm"
        anchors.fill: parent
        z: 2
        sourceComponent: OpcionesCalibracionAtm { edicionPermitida: raiz.edicionPermitida }
    }

    Flickable {
        opacity: raiz.vista === "" ? 1 : 0
        visible: opacity > 0
        enabled: raiz.vista === ""
        Behavior on opacity {
            enabled: !Movimiento.instantaneo
            NumberAnimation { duration: Movimiento.crossfadeMs; easing.type: Easing.InOutQuad }
        }
        anchors.top: bandaError.bottom; anchors.topMargin: Escala.px(8)
        anchors.bottom: parent.bottom
        width: parent.width
        contentHeight: columnaMant.height + Escala.px(24)
        clip: true
        interactive: contentHeight > height
    // Horizontal: dos bloques lado a lado (acciones y datos a la izquierda;
    // registro e intervalos a la derecha); en vertical, uno debajo de otro con
    // el mismo espacio que daba la columna única
    Grid {
        id: columnaMant
        width: parent.width
        columns: Escala.horizontal ? 2 : 1
        rowSpacing: Escala.px(6)
        columnSpacing: Escala.px(40)
        readonly property real anchoBloque: Escala.horizontal ? (width - columnSpacing) / 2 : width
    Column {
        id: bloquePrincipal
        width: columnaMant.anchoBloque
        spacing: Escala.px(6)

        // ── O2f (tanda 6): calibración atmosférica e impresiones ────────────
        Rectangle {
            objectName: "mensajeImpresionMantenimiento"
            Accessible.role: Accessible.Button
            Accessible.name: I18n.t("acciones.cerrar", I18n.lang)
            visible: impresiones.mensaje !== ""
            width: parent.width
            height: visible ? textoImpresion.implicitHeight + Escala.px(28) : 0
            radius: Escala.px(12)
            color: impresiones.mensaje === "calibracion_atm.impreso" ? Colores.accionFondoTenue
                                                                     : Colores.peligroFondo
            Text {
                id: textoImpresion
                anchors.fill: parent; anchors.margins: Escala.px(14)
                verticalAlignment: Text.AlignVCenter
                wrapMode: Text.WordWrap
                text: impresiones.mensaje !== "" ? I18n.t(impresiones.mensaje, I18n.lang) : ""
                color: impresiones.mensaje === "calibracion_atm.impreso" ? Colores.accionPrimarioTexto
                                                                         : Colores.peligroTexto
                font.family: Tipografia.familia
                font.pixelSize: Escala.fuente(22)
            }
            MouseArea { anchors.fill: parent; anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height)); onClicked: impresiones.limpiarMensaje() }
        }
        Repeater {
            model: [{ clave: "calibrar", texto: "calibracion_atm.boton_calibrar" },
                    { clave: "prueba", texto: "calibracion_atm.boton_prueba" },
                    { clave: "ganancias", texto: "calibracion_atm.boton_ganancias" }]
            delegate: Rectangle {
                id: accion
                required property var modelData
                objectName: "botonMant_" + modelData.clave
                // FASE 6: impresión asíncrona; sin doble envío mientras una está en vuelo
                readonly property string claveOperacion: modelData.clave === "prueba" ? "imprimir_prueba"
                                                       : modelData.clave === "ganancias" ? "imprimir_ganancias" : ""
                readonly property string estadoOperacion: impresiones.operacionEnCurso && claveOperacion !== ""
                                                          ? impresiones.estadoDe(claveOperacion) : "inactiva"
                readonly property bool habilitado: raiz.edicionPermitida
                                                   && (claveOperacion === "" || !impresiones.operacionEnCurso)
                width: bloquePrincipal.width; height: Escala.px(88)
                radius: Escala.px(12)
                color: Colores.fondoSutil
                border.color: Colores.bordeCampo
                opacity: habilitado ? 1.0 : 0.4
                Text {
                    anchors.left: parent.left; anchors.leftMargin: Escala.px(20)
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - Escala.px(80)
                    // D8-5.4: sin recorte; dos líneas o letra menor dentro de la fila
                    height: parent.height; verticalAlignment: Text.AlignVCenter
                    wrapMode: Text.Wrap
                    fontSizeMode: Text.Fit; minimumPixelSize: Escala.fuenteMinima
                    text: accion.estadoOperacion === "enviando" ? I18n.t("operacion.procesando", I18n.lang)
                          : accion.estadoOperacion === "verificando" ? I18n.t("operacion.verificando", I18n.lang)
                          : I18n.t(accion.modelData.texto, I18n.lang)
                    color: Colores.textoPrimario
                    font.family: Tipografia.familia
                    font.weight: Tipografia.pesoSemiBold
                    font.pixelSize: Escala.fuente(28)
                }
                Text {
                    anchors.right: parent.right; anchors.rightMargin: Escala.px(20)
                    anchors.verticalCenter: parent.verticalCenter
                    text: ">"
                    color: Colores.textoGuia
                    font.family: Tipografia.familia
                    font.pixelSize: Escala.fuente(30)
                }
                MouseArea {
                    Accessible.role: Accessible.Button
                    Accessible.name: I18n.t(accion.modelData.texto, I18n.lang)
                    anchors.fill: parent
                    anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height))   // tanda responsive: zona táctil mínima
                    enabled: accion.habilitado
                    onClicked: {
                        Movimiento.registrarOrigen(accion)
                        if (accion.modelData.clave === "calibrar")
                            raiz.vista = "calibracion_atm"
                        else if (accion.modelData.clave === "prueba")
                            impresiones.imprimirPrueba()
                        else
                            impresiones.imprimirGanancias()
                    }
                }
            }
        }

        Dato {
            objectName: "datoProximoVencimiento"
            rotulo: I18n.t("menu.proximo_vencimiento", I18n.lang)
            valor: control.vencido ? I18n.t("menu.vencido", I18n.lang) : control.proximo
            tinta: control.vencido ? Colores.peligroTexto : Colores.textoPrimario
        }
        Dato {
            objectName: "datoUltimoMantenimiento"
            rotulo: I18n.t("menu.ultimo_mantenimiento", I18n.lang)
            valor: control.ultimo
        }
        Dato {
            objectName: "datoCiclosRestantes"
            rotulo: I18n.t("menu.ciclos_restantes", I18n.lang)
            valor: control.ciclosRestantes
        }
        Text {
            objectName: "notaMantenimientoSinDato"
            visible: control.estado === "sin_dato"
            width: parent.width
            wrapMode: Text.WordWrap
            text: I18n.t("opciones.mant_sin_dato", I18n.lang)
            color: Colores.advertenciaTexto
            font.family: Tipografia.familia
            font.pixelSize: Escala.fuente(22)
        }
    }
    Column {
        id: bloqueRegistro
        width: columnaMant.anchoBloque
        spacing: Escala.px(6)

        Text {
            width: parent.width
            topPadding: Escala.px(Escala.horizontal ? 0 : 24)
            text: I18n.t("opciones.mant_tipo", I18n.lang)
            color: Colores.textoSecundario
            font.family: Tipografia.familia
            font.pixelSize: Escala.fuente(24)
        }
        Flow {
            width: parent.width
            spacing: Escala.px(10)
            Repeater {
                model: control.tipos
                delegate: Rectangle {
                    id: chip
                    required property string modelData
                    readonly property bool activo: modelData === raiz.tipoElegido
                    objectName: "tipo_" + modelData
                    Accessible.role: Accessible.RadioButton
                    Accessible.name: I18n.t("opciones.mant_tipo_" + chip.modelData, I18n.lang)
                    Accessible.checkable: true
                    Accessible.checked: chip.activo
                    width: textoChip.implicitWidth + Escala.px(48)
                    height: Escala.px(80)
                    radius: Escala.px(40)
                    color: activo ? Colores.accionPrimario : Colores.fondoSutil
                    Text {
                        id: textoChip
                        anchors.centerIn: parent
                        text: I18n.t("opciones.mant_tipo_" + chip.modelData, I18n.lang)
                        color: chip.activo ? Colores.textoSobreAccion : Colores.textoPrimario
                        font.family: Tipografia.familia
                        font.weight: Tipografia.pesoSemiBold
                        font.pixelSize: Escala.fuente(24)
                    }
                    MouseArea { anchors.fill: parent; anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height)); onClicked: raiz.tipoElegido = chip.modelData }
                }
            }
        }
        Rectangle {
            objectName: "botonRegistrarMantenimiento"
            readonly property bool habilitado: raiz.edicionPermitida
                                               && control.pendientes.registro === undefined
            width: parent.width; height: Escala.px(96)
            radius: Escala.px(12)
            color: Colores.accionPrimario
            opacity: habilitado ? 1.0 : 0.4
            Text {
                anchors.centerIn: parent
                text: control.pendientes.registro !== undefined
                      ? I18n.t("opciones.guardando", I18n.lang)
                      : I18n.t("opciones.mant_registrar", I18n.lang)
                color: Colores.textoSobreAccion
                font.family: Tipografia.familia
                font.weight: Tipografia.pesoSemiBold
                font.pixelSize: Escala.fuente(28)
            }
            MouseArea {
                Accessible.role: Accessible.Button
                Accessible.name: I18n.t("opciones.mant_registrar", I18n.lang)
                anchors.fill: parent
                anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height))   // tanda responsive: zona táctil mínima
                enabled: parent.habilitado
                onClicked: confirmar.abrir()
            }
        }

        // ── Intervalos (B3, tanda 4) ────────────────────────────────────────
        Text {
            width: parent.width
            topPadding: Escala.px(32)
            text: I18n.t("opciones.mant_intervalos", I18n.lang)
            color: Colores.textoSecundario
            font.family: Tipografia.familia
            font.pixelSize: Escala.fuente(24)
        }
        CampoIntervalo {
            objectName: "campoIntervalo_dias"
            clave: "dias"
            rotulo: I18n.t("opciones.mant_intervalo_dias", I18n.lang)
            unidad: I18n.t("opciones.mant_unidad_dias", I18n.lang)
            valor: raiz.diasMostrado
            maximo: control.diasMax
            onElegido: (v) => raiz.diasNuevo = v
        }
        CampoIntervalo {
            objectName: "campoIntervalo_ciclos"
            clave: "ciclos"
            rotulo: I18n.t("opciones.mant_intervalo_ciclos", I18n.lang)
            unidad: I18n.t("opciones.mant_unidad_ciclos", I18n.lang)
            valor: raiz.ciclosMostrado
            maximo: control.ciclosMax
            onElegido: (v) => raiz.ciclosNuevo = v
        }
        Text {
            width: parent.width
            wrapMode: Text.WordWrap
            text: I18n.t("opciones.mant_intervalos_ayuda", I18n.lang)
            color: Colores.textoGuia
            font.family: Tipografia.familia
            font.pixelSize: Escala.fuente(20)
        }
        Rectangle {
            objectName: "botonGuardarIntervalos"
            readonly property bool habilitado: raiz.edicionPermitida && raiz.intervalosModificados
                                               && raiz.diasMostrado >= 0 && raiz.ciclosMostrado >= 0
            width: parent.width; height: Escala.px(96)
            radius: Escala.px(12)
            color: Colores.accionPrimario
            opacity: habilitado ? 1.0 : 0.4
            Text {
                anchors.centerIn: parent
                text: control.pendientes.intervalos !== undefined
                      ? I18n.t("opciones.guardando", I18n.lang)
                      : I18n.t("opciones.mant_guardar_intervalos", I18n.lang)
                color: Colores.textoSobreAccion
                font.family: Tipografia.familia
                font.weight: Tipografia.pesoSemiBold
                font.pixelSize: Escala.fuente(28)
            }
            MouseArea {
                Accessible.role: Accessible.Button
                Accessible.name: I18n.t("opciones.mant_guardar_intervalos", I18n.lang)
                anchors.fill: parent
                anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height))   // tanda responsive: zona táctil mínima
                enabled: parent.habilitado
                onClicked: {
                    // el desenlace llega por onCambioResuelto (más abajo)
                    control.guardarIntervalos(raiz.diasMostrado, raiz.ciclosMostrado)
                }
            }
        }
    }
    }
    }

    DialogoConfirmacion {
        id: confirmar
        objectName: "confirmarMantenimiento"
        mensaje: I18n.t("opciones.mant_confirmar", I18n.lang,
                        { tipo: I18n.t("opciones.mant_tipo_" + raiz.tipoElegido, I18n.lang) })
        textoConfirmar: I18n.t("opciones.mant_registrar", I18n.lang)
        textoCancelar: I18n.t("acciones.cancelar", I18n.lang)
        onConfirmado: { cerrar(); control.registrar(raiz.tipoElegido) }
    }
}
