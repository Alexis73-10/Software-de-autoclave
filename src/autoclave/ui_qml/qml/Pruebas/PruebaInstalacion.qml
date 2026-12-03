pragma ComponentBehavior: Bound
import QtQuick
import Tema
import "../Pantallas"
import "../Componentes"

// PRUEBA (planeacion_menu_instalacion_ui.md): arnés del asistente de instalación.
// NO es parte de la navegación de producción: lo abre ui_qml/prueba_instalacion.py.
// No escribe ningún perfil ni toca el backend: el puente es de EJEMPLO
// (capacidades por clase copiadas de installation/equipment.py; acepta el código
// de activación ABCDEFGHIJKL; instalar() solo devuelve ok). Mismo escalado que Main.qml.
Window {
    id: ventana
    width: 600; height: 960
    visible: true
    color: Colores.fondoMarinoOscuro


    // Orientación del lienzo (tanda horizontal): la del tamaño de esta ventana


    Binding { target: Escala; property: "horizontal"; value: Escala.esHorizontal(ventana.width, ventana.height) }
    // escala de Windows de la pantalla (zonas táctiles, tanda responsive)
    readonly property real dprPantalla: Screen.devicePixelRatio
    Binding { target: Escala; property: "dpr"; value: ventana.dprPantalla }
    Binding { target: Escala; property: "anchoLienzo"; value: Escala.anchoLienzoPara(ventana.width, ventana.height) }
    Binding { target: Escala; property: "altoLienzo"; value: Escala.altoLienzoPara(ventana.width, ventana.height) }


    Binding {
        target: Escala
        property: "factor"
        value: Escala.factorPara(ventana.width, ventana.height)
    }

    QtObject {
        id: puenteEjemplo
        readonly property var clases: [
            { valor: "mesa_n",     vacio: false, chaqueta: false, liquidos: false, puertasMax: 1, enfriamientoMax: 0 },
            { valor: "mesa_b",     vacio: true,  chaqueta: false, liquidos: false, puertasMax: 1, enfriamientoMax: 0 },
            { valor: "mesa_b_lab", vacio: true,  chaqueta: false, liquidos: true,  puertasMax: 1, enfriamientoMax: 0 },
            { valor: "piso",       vacio: true,  chaqueta: true,  liquidos: false, puertasMax: 2, enfriamientoMax: 4 },
            { valor: "piso_lab",   vacio: true,  chaqueta: true,  liquidos: true,  puertasMax: 2, enfriamientoMax: 4 }
        ]
        // Contrato nuevo: devuelve "" si el código vale, o la clave i18n del error
        function validarCodigo(serie, codigo, modo, serieOriginal, modeloOriginal) {
            return codigo.toUpperCase() === "ABCDEFGHIJKL" ? "" : "instalacion.error_codigo"
        }
        function validarOriginal(campo, texto) {
            if (texto.length > 0) return ""
            return campo === "serie" ? "instalacion.error_serie_original" : "instalacion.error_modelo_original"
        }
        // Paso Cableado (CMP-09/11): plan y exportación de EJEMPLO
        function planIO(perfil) {
            const filas = []
            for (let i = 1; i <= 10; i++)
                filas.push({ grupo: "DO", etiqueta: "DO " + (i < 10 ? "0" : "") + i, funcion: "f" + i, nombre: "Función de ejemplo " + i })
            filas.push({ grupo: "DI", etiqueta: "DI 01", funcion: "di1", nombre: "Paro de emergencia" })
            filas.push({ grupo: "AI_TEMP", etiqueta: "RTD 01", funcion: "t1", nombre: "Temperatura de cámara" })
            return { ok: true, error: "", compactada: true, pendientes: 10, salidas: 10, filas: filas }
        }
        function exportarListado(perfil) {
            return { ok: true, rutas: ["C:/ejemplo/listado_cableado.txt"], usb: false, error: "" }
        }
        function instalar(perfil) {
            console.log("PRUEBA instalar():", JSON.stringify(perfil))
            return { ok: true }
        }
    }

    Item {
        id: lienzo
        width: Escala.px(Escala.anchoLienzo)
        height: Escala.px(Escala.altoLienzo)
        anchors.centerIn: parent
        clip: true

        Instalacion {
            anchors.fill: parent
            puente: puenteEjemplo
            teclado: panelTeclado
            onInstalacionCompletada: console.log("PRUEBA: instalacionCompletada")
        }
        PanelTeclado {
            id: panelTeclado
        }
    }
}
