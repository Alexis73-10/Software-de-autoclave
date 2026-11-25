pragma ComponentBehavior: Bound
import QtQuick
import Tema
import Autoclave.I18n

// PROVISIONAL (sin diseño): información del equipo, abre al tocar el recuadro
// de modelo/serie. Filas de InfoEquipo.filas: {clave, valor, disponible}.
// valor null -> dato aún desconocido (sistema.sin_lectura); disponible false
// -> sin fuente en el software (equipo.no_disponible). valorClave (opcional)
// -> el valor es un texto de la sección "equipo" (p.ej. emparejamiento del
// módulo E/S, E6).
PanelModal {
    id: raiz
    Accessible.role: Accessible.Dialog
    Accessible.name: titulo
    altoTarjeta: Escala.px(1500)

    property var filas: []
    // ComandosSistema (E5): "Apagar equipo" solo en la ventana principal (§16)
    property QtObject comandosSistema: null
    // AJ-01 (ajustes 28-oct): la pantalla de ciclo lo fija en false (tampoco
    // en la espera de CONFIRMAR); con el equipo en CICLO o sin dato del
    // estado no se ofrece en ninguna pantalla (falla cerrada)
    property bool permiteApagar: true
    readonly property bool puedeApagar: (comandosSistema?.ventanaPrincipal ?? false)
                                        && permiteApagar
                                        && (comandosSistema?.fueraDeCiclo ?? false)
    // Si deja de poder apagarse con el panel abierto, no queda un diálogo vivo
    onPuedeApagarChanged: if (!puedeApagar) confirmarApagar.cerrar()
    property string sinLectura: "—"
    // Texto de la sección "equipo"; la clave misma si no existe (como antes de F1)
    function textoEquipo(clave) {
        return I18n.existe("equipo." + clave, I18n.lang) ? I18n.t("equipo." + clave, I18n.lang) : clave
    }

    // Tanda horizontal (9-nov): en el lienzo horizontal la tarjeta va casi a
    // todo el ancho y las filas en dos columnas (de arriba abajo, luego la
    // segunda), con desplazamiento si no caben. En vertical, la lista de siempre.
    anchoRecuadroHorizontal: Escala.px(1824)
    readonly property real _separacionColumnas: Escala.px(64)

    component FilaEquipo: Item {
        id: fila
        required property var modelData
        // parte del ancho para el rótulo (el valor, el resto)
        property real fraccionRotulo: 0.5
        height: Escala.px(76)

        Text {
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width * fila.fraccionRotulo
            text: raiz.textoEquipo(fila.modelData.clave)
            fontSizeMode: Text.HorizontalFit; minimumPixelSize: Escala.fuenteMinima
            color: Colores.textoSecundario
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoMedium
            font.pixelSize: Escala.fuente(Tipografia.campoEtiquetaTam)
        }
        Text {
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width * (1 - fila.fraccionRotulo)
            horizontalAlignment: Text.AlignRight
            text: !fila.modelData.disponible ? I18n.t("equipo.no_disponible", I18n.lang)
                : fila.modelData.valorClave ? raiz.textoEquipo(fila.modelData.valorClave)
                : (fila.modelData.valor ?? raiz.sinLectura)
            fontSizeMode: Text.HorizontalFit; minimumPixelSize: Escala.fuenteMinima
            color: fila.modelData.disponible ? Colores.textoPrimario : Colores.textoGuia
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoSemiBold
            font.pixelSize: Escala.fuente(Tipografia.campoValorTam)
        }
        Rectangle {
            anchors.bottom: parent.bottom
            width: parent.width; height: Escala.px(1)
            color: Colores.bordeDivisor
        }
    }

    ListView {
        visible: !Escala.horizontal
        anchors.left: parent.left; anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: raiz.puedeApagar ? zonaApagar.top : parent.bottom
        clip: true
        model: Escala.horizontal ? [] : raiz.filas
        delegate: FilaEquipo {
            width: ListView.view.width
        }
    }

    Flickable {
        id: columnasEquipo
        objectName: "columnasEquipo"
        visible: Escala.horizontal
        anchors.left: parent.left; anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: raiz.puedeApagar ? zonaApagar.top : parent.bottom
        anchors.bottomMargin: raiz.puedeApagar ? Escala.px(16) : 0
        clip: true
        contentHeight: rejillaEquipo.height
        boundsBehavior: Flickable.StopAtBounds
        interactive: contentHeight > height

        Grid {
            id: rejillaEquipo
            readonly property int n: Escala.horizontal ? (raiz.filas ? raiz.filas.length : 0) : 0
            columns: 2
            rows: Math.max(1, Math.ceil(n / 2))
            flow: Grid.TopToBottom
            columnSpacing: raiz._separacionColumnas
            Repeater {
                model: Escala.horizontal ? raiz.filas : []
                delegate: FilaEquipo {
                    width: (columnasEquipo.width - raiz._separacionColumnas) / 2
                    // la columna es más angosta que en vertical: el rótulo, más largo, toma más
                    fraccionRotulo: 0.56
                }
            }
        }
    }

    // PROVISIONAL (sin diseño): Apagar equipo (fin de ciclo §16, D-20). Desde
    // A1 (tanda 3) el backend lo permite en cualquier estado salvo ciclo /
    // estado seguro actuando, también con la cámara NO segura (solo se avisa).
    Column {
        id: zonaApagar
        visible: raiz.puedeApagar
        anchors.left: parent.left; anchors.right: parent.right
        anchors.bottom: parent.bottom
        spacing: Escala.px(8)
        // D8-3.21: Windows rechazó el apagado; el software ya se detuvo
        Text {
            objectName: "mensajeApagadoRechazado"
            width: parent.width
            visible: raiz.comandosSistema?.apagadoRechazado ?? false
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            text: I18n.t("equipo.apagado_windows_rechazado", I18n.lang)
            color: Colores.advertenciaTexto
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoBold
            font.pixelSize: Escala.fuente(20)
        }
        Text {
            objectName: "mensajeApagar"
            width: parent.width
            visible: text.length > 0
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            text: (raiz.comandosSistema?.mensaje ?? "").length > 0
                  ? I18n.t("equipo.apagar_rechazado", I18n.lang,
                           {motivo: raiz.comandosSistema.mensaje}) : ""
            color: Colores.advertenciaTexto
            font.family: Tipografia.familia
            font.pixelSize: Escala.fuente(18)
        }
        Rectangle {
            objectName: "botonApagarEquipo"
            Accessible.role: Accessible.Button
            Accessible.name: I18n.t("equipo.apagar", I18n.lang)
            anchors.horizontalCenter: parent.horizontalCenter
            width: textoApagar.implicitWidth + Escala.px(64)
            height: Escala.px(72)
            radius: Escala.px(36)
            color: Colores.peligroFuerte
            opacity: (raiz.comandosSistema?.ocupado ?? false) ? 0.5 : 1.0
            Text {
                id: textoApagar
                anchors.centerIn: parent
                text: I18n.t("equipo.apagar", I18n.lang)
                color: Colores.textoSobreAccion
                font.family: Tipografia.familia
                font.weight: Tipografia.pesoBold
                font.pixelSize: Escala.fuente(22)
            }
            MouseArea { anchors.fill: parent; anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height)); onClicked: confirmarApagar.abrir() }
        }
    }

    DialogoConfirmacion {
        id: confirmarApagar
        objectName: "confirmarApagar"
        mensaje: I18n.t("equipo.apagar_pregunta", I18n.lang)
                 + ((raiz.comandosSistema?.camaraNoSegura ?? true)
                    ? "\n\n" + I18n.t("equipo.apagar_camara_no_segura", I18n.lang) : "")
        textoConfirmar: I18n.t("equipo.apagar", I18n.lang)
        textoCancelar: I18n.t("acciones.cancelar", I18n.lang)
        colorConfirmar: Colores.peligroFuerte
        onConfirmado: { cerrar(); if (raiz.puedeApagar) raiz.comandosSistema?.apagarEquipo() }
    }
}
