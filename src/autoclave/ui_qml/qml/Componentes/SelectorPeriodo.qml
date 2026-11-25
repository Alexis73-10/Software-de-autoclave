pragma ComponentBehavior: Bound
import QtQuick
import Tema
import Autoclave.I18n

// Selector de periodo de calendario del Historial y de Reportes: filtros
// Diario / Semanal / Mensual y, debajo, el periodo entre flechas (anterior /
// siguiente; la siguiente se apaga en el periodo actual). Solo presentación: el
// periodo lo lleva el puente (domain/navegador_periodo.py).
// Medidas en px del mockup escaladas con `escala` (convención m(), D-18).
// DISEÑO PROVISIONAL: sin diseño del diseñador.
Column {
    id: raiz

    Accessible.role: Accessible.Grouping
    Accessible.name: rotulo

    property real escala: 1
    property string periodo: "dia"      // filtro marcado
    property string rotulo: ""          // "Octubre 2026"
    property bool esActual: true
    // Reportes (REP-02): cuarto filtro «Año»
    property bool conAnio: false
    readonly property var filtros: conAnio
        ? [["dia", "reportes.periodo_dia"], ["semana", "reportes.periodo_semana"], ["mes", "reportes.periodo_mes"],
           ["anio", "reportes.periodo_anio"]]
        : [["dia", "menu.filtro_diario"], ["semana", "menu.filtro_semanal"], ["mes", "menu.filtro_mensual"]]

    signal elegido(string periodo)
    signal movido(int pasos)

    function m(v) { return v * escala }
    function fuente(v) { return Math.max(1, Math.round(m(v))) }

    spacing: m(20)

    Row {
        spacing: raiz.m(16)
        Repeater {
            model: raiz.filtros
            Rectangle {
                id: filtro
                required property var modelData
                readonly property bool marcado: raiz.periodo === modelData[0]
                objectName: "filtro_" + modelData[0]
                Accessible.role: Accessible.RadioButton
                Accessible.name: I18n.t(filtro.modelData[1], I18n.lang)
                Accessible.checkable: true
                Accessible.checked: marcado
                width: raiz.m(200); height: raiz.m(60)
                radius: height / 2
                color: marcado ? Colores.accionPrimario : Colores.fondoSutil
                border.width: marcado ? 0 : raiz.m(2)
                border.color: Colores.bordeDivisor
                Text {
                    anchors.centerIn: parent
                    text: I18n.t(filtro.modelData[1], I18n.lang)
                    color: filtro.marcado ? Colores.textoSobreAccion : Colores.textoPrimario
                    font.family: Tipografia.familia
                    font.weight: Tipografia.pesoSemiBold
                    font.pixelSize: raiz.fuente(22)
                }
                MouseArea { anchors.fill: parent; anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height)); onClicked: raiz.elegido(filtro.modelData[0]) }
            }
        }
    }

    component Flecha: Item {
        id: flecha
        Accessible.role: Accessible.Button
        Accessible.name: I18n.t(flecha.atras ? "accesible.selector_periodo_anterior" : "accesible.selector_periodo_siguiente", I18n.lang)
        property bool atras: true
        property bool habilitada: true
        signal pulsada()
        width: raiz.m(96); height: parent.height
        opacity: habilitada ? 1 : 0.25
        Rectangle {
            anchors.centerIn: parent
            width: raiz.m(72); height: width; radius: width / 2
            color: Colores.fondoSutil
            border.width: raiz.m(2); border.color: Colores.bordeDivisor
        }
        // tinta de chevron_derecha.svg = [12.8, 4.3, 35.2, 43.8]
        IconoColor {
            readonly property real _k: raiz.m(26) / (43.8 - 4.3)
            width: 48 * _k; height: width
            anchors.centerIn: parent
            rotation: flecha.atras ? 180 : 0
            source: "../../assets/iconos/mono/chevron_derecha.svg"
            color: Colores.textoPrimario
        }
        MouseArea { anchors.fill: parent; anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height)); enabled: flecha.habilitada; onClicked: flecha.pulsada() }
    }

    Item {
        width: raiz.width
        height: raiz.m(72)
        Flecha {
            objectName: "flechaAnterior"
            onPulsada: raiz.movido(-1)
        }
        Text {
            objectName: "rotuloPeriodo"
            anchors.centerIn: parent
            width: parent.width - raiz.m(220)
            horizontalAlignment: Text.AlignHCenter
            fontSizeMode: Text.HorizontalFit; minimumPixelSize: Escala.fuenteMinima
            text: raiz.rotulo
            color: Colores.textoPrimario
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoBold
            font.pixelSize: raiz.fuente(28)
        }
        Flecha {
            objectName: "flechaSiguiente"
            anchors.right: parent.right
            atras: false
            habilitada: !raiz.esActual
            onPulsada: raiz.movido(1)
        }
    }
}
