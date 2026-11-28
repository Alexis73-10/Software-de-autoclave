pragma ComponentBehavior: Bound
import QtQuick
import Tema
import Autoclave.Controllers
import Autoclave.Unidades
import "../Componentes"
import Autoclave.I18n

// OPCIONES › Parámetros del equipo (O2a, tanda 6; mockups 3, 4 y 5 aprobados).
// Entrada: tarjetas de submenú en 2 columnas (las entrega el backend según el
// perfil, D9-3: Puerta, Cámara segura, Impresión, Drenaje, Empaque, Chaqueta y
// Sistema; sin Puerta ni Empaque con puertas simples) y Configuración de la
// máquina a lo ancho.
// Submenú: filas con nombre, rango y defecto, y valor actual con su unidad;
// cada fila abre la ventana de ajuste (la misma de Parámetros del ciclo).
// Configuración de la máquina: idioma, temperatura y presión con confirmación
// (permisos de la decisión 1.9), serie y modelo en solo lectura.
// Permisos: domain/permisos_opciones (motivo* del controlador); el backend es
// la autoridad (403/409). Valores de presión y temperatura por Unidades.
Item {
    id: raiz
    objectName: "opcionesParametrosEquipo"

    property bool edicionPermitida: false      // estado y rol (OpcionesController)
    property QtObject teclado: null            // PanelTeclado de la ventana
    property string rol: ""
    property string estadoMaquina: ""

    // Puede cambiar parámetros: la sección lo permite y el backend lo aceptaría
    readonly property bool editable: edicionPermitida && control.motivoParametro === ""
    // un valor ya enviado no es «cambio sin guardar» (lo cubre guardandoParametro)
    readonly property bool cambiosPendientes: ajuste.cambiado && !ajuste.guardando
    // Un parámetro del equipo se está guardando o verificando: OPCIONES no
    // deja salir (Inicio, cajón, Cerrar sesión) hasta el desenlace
    readonly property bool guardandoParametro: control.parametroPendiente

    ParametrosEquipoController {
        id: control
        objectName: "parametrosEquipoController"
        rol: raiz.rol
        estadoMaquina: raiz.estadoMaquina
    }
    readonly property alias controlador: control
    Component.onCompleted: control.cargar()

    // AJUSTES 2026-11-02 (paso 2, fase 2): envíos sin bloquear la pantalla.
    // `pendientes` (clave -> "enviando"/"verificando"): "idioma", "unidades",
    // "impresora" (optimistas) y "param:<clave>" (parámetro guardándose: se
    // muestra el valor vigente con «Guardando…» y su edición queda bloqueada).
    function pendiente(clave) { return control.pendientes[clave] !== undefined }

    // Atrás: cierra la ventana de ajuste, luego sube del submenú a la entrada.
    // Mientras un parámetro se guarda, Atrás no hace nada: la ventana de ajuste
    // sigue abierta con «Guardando…» y se cierra sola al aceptarse.
    function retroceder() {
        if (control.parametroPendiente)
            return true
        if (ajuste.abierto) {
            if (ajuste.cambiado && ajuste.editable)
                dialogoGuardarAjuste.abrir()
            else
                ajuste.cerrar()
            return true
        }
        return control.volver()
    }

    function nombreGrupo(g) { return I18n.t("opciones.equipo_grupos." + g, I18n.lang) }
    function etiqueta(clave) {
        const k = "parametros_equipo." + clave
        return I18n.existe(k, I18n.lang) ? I18n.t(k, I18n.lang) : clave
    }
    function descripcion(clave) {
        const k = "parametros_equipo_desc." + clave
        return I18n.existe(k, I18n.lang) ? I18n.t(k, I18n.lang) : ""
    }
    function convertible(p) {
        return p !== null && p !== undefined
               && Unidades.unidadIngreso(p.unidad || "", p.clave, p.clase || "", Unidades.version) !== ""
    }
    function textoP(valor, p) {
        if (valor === null || valor === undefined || !p)
            return "—"
        if (convertible(p))
            return Unidades.parametro(valor, p.unidad || "", p.clave, p.clase || "")
        const t = p.tipo === "float" ? Number(valor).toFixed(1) : String(valor)
        return p.unidad ? t + " " + p.unidad : t
    }
    // A7 (tanda 27): mensaje de rechazo con sus valores (kPa del backend) en la
    // unidad vigente; diferencia (márgenes) con Unidades.dpres
    readonly property var _presionAbs: ({ unidad: "kPa", clave: "", clase: "absoluto", tipo: "float" })
    readonly property var _presionDif: ({ unidad: "kPa", clave: "", clase: "diferencia", tipo: "float" })
    function textoMensaje(clave) {
        if (clave === "")
            return ""
        const vals = control.valoresMensaje || {}
        const args = {}
        for (const k in vals)
            args[k] = raiz.textoP(vals[k].v, vals[k].dif ? raiz._presionDif : raiz._presionAbs)
        return I18n.t(clave, I18n.lang, args)
    }
    // rango efectivo (backend, misma validación que el guardado): solo si difiere del nominal
    function tieneRangoEfectivo(p) {
        return p !== null && p !== undefined
               && p.min_efectivo !== null && p.min_efectivo !== undefined
               && p.max_efectivo !== null && p.max_efectivo !== undefined
               && (p.min_efectivo !== p.min || p.max_efectivo !== p.max)
    }
    function fechaHora(ts) {
        const m = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec(String(ts || ""))
        return m ? m[3] + "/" + m[2] + "/" + m[1] + " " + m[4] + ":" + m[5] : String(ts || "")
    }
    function textoModificacion(mod) {
        return mod ? I18n.t("opciones.ultima_modificacion", I18n.lang,
                            { usuario: mod.usuario, fecha: fechaHora(mod.fecha) })
                   : I18n.t("opciones.sin_cambios", I18n.lang)
    }
    function textoMotivo() {
        if (!raiz.edicionPermitida || control.motivoParametro === "rol")
            return ""                           // ya lo dice el aviso de OPCIONES
        return control.motivoParametro === "ciclo" ? I18n.t("opciones.equipo_motivo_ciclo", I18n.lang) : ""
    }

    // ---- banda de error ----
    Rectangle {
        id: bandaError
        objectName: "errorParametrosEquipo"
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
                             { motivo: raiz.textoMensaje(control.mensaje) })
                    : raiz.textoMensaje(control.mensaje)
            color: Colores.peligroTexto
            font.family: Tipografia.familia
            font.pixelSize: Escala.fuente(22)
        }
        MouseArea { anchors.fill: parent; anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height)); onClicked: control.limpiarMensaje() }
    }

    // «Cargando…» mientras llegan las lecturas del backend
    component IndicadorCargando: Text {
        visible: control.cargando
        width: parent ? parent.width : 0
        text: I18n.t("opciones.cargando", I18n.lang)
        color: Colores.textoGuia
        font.family: Tipografia.familia
        font.pixelSize: Escala.fuente(20)
    }

    // Desenlace de un parámetro guardado: aceptado cierra la ventana de
    // ajuste; rechazado la deja abierta con el motivo
    Connections {
        target: control
        // la relectura trae el parámetro nuevo: «Actual» y `cambiado` lo siguen
        function onParametrosGrupoChanged() {
            if (!ajuste.abierto || !ajuste.param)
                return
            const p = control.parametro(ajuste.param.clave)
            if (p)
                ajuste.param = p
        }
        function onCambioResuelto(clave, ok, mensaje) {
            if (!ajuste.abierto || !ajuste.param || clave !== "param:" + ajuste.param.clave)
                return
            if (ok)
                ajuste.cerrar()
            else
                ajuste.errorIngreso = mensaje !== "" ? raiz.textoMensaje(mensaje) : ""
        }
    }

    // ======================= entrada: tarjetas de submenú =======================
    component TarjetaGrupo: Rectangle {
        id: tarjeta
        property string grupo: ""
        objectName: "tarjeta_" + grupo
        height: Escala.px(200)
        radius: Escala.px(18)
        color: Colores.fondoSutil
        border.color: Colores.bordeDivisor
        border.width: Escala.px(1)
        Column {
            anchors.left: parent.left; anchors.right: flecha.left
            anchors.leftMargin: Escala.px(24); anchors.rightMargin: Escala.px(8)
            anchors.verticalCenter: parent.verticalCenter
            spacing: Escala.px(8)
            Text {
                width: parent.width
                wrapMode: Text.WordWrap
                text: raiz.nombreGrupo(tarjeta.grupo)
                color: Colores.textoPrimario
                font.family: Tipografia.familia
                font.weight: Tipografia.pesoBold
                font.pixelSize: Escala.fuente(30)
            }
            Text {
                width: parent.width
                wrapMode: Text.WordWrap
                text: I18n.t("opciones.equipo_grupos_desc." + tarjeta.grupo, I18n.lang)
                color: Colores.textoGuia
                font.family: Tipografia.familia
                font.pixelSize: Escala.fuente(20)
            }
        }
        Text {
            id: flecha
            anchors.right: parent.right; anchors.rightMargin: Escala.px(20)
            anchors.verticalCenter: parent.verticalCenter
            text: "›"
            color: Colores.textoGuia
            font.pixelSize: Escala.fuente(44)
        }
        MouseArea {
            Accessible.role: Accessible.Button
            Accessible.name: raiz.nombreGrupo(tarjeta.grupo)
            anchors.fill: parent
            anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height))   // tanda responsive: zona táctil mínima
            onClicked: { Movimiento.registrarOrigen(tarjeta); control.abrirGrupo(tarjeta.grupo) }
        }
    }

    // Movimiento (31-oct): la tarjeta tocada se expande hasta la zona de contenido
    // y vuelve a ella; las tres vistas se funden entre sí
    Item {
        id: areaVistas
        anchors.top: bandaError.bottom; anchors.topMargin: Escala.px(8)
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
    }
    ElementoCompartido {
        id: compartidoGrupo
        objectName: "elementoCompartidoGrupoEquipo"
        anchors.fill: parent
        destino: areaVistas
        colorOrigen: Colores.fondoSutil
        radioOrigen: Escala.px(18)
        radioDestino: 0
    }
    Connections {
        target: control
        function onGrupoChanged() {
            if (control.grupo !== "")
                compartidoGrupo.abrir(Movimiento.tomarOrigen())
            else
                compartidoGrupo.cerrar()
        }
    }

    Item {
        id: vistaEntrada
        objectName: "vistaEntradaEquipo"
        opacity: control.grupo === "" ? 1 : 0
        visible: opacity > 0
        enabled: control.grupo === ""
        Behavior on opacity {
            enabled: !Movimiento.instantaneo
            NumberAnimation { duration: Movimiento.crossfadeMs; easing.type: Easing.InOutQuad }
        }
        anchors.top: bandaError.bottom; anchors.topMargin: Escala.px(8)
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        Column {
            width: parent.width
            spacing: Escala.px(20)
            Text {
                objectName: "guiaParametrosEquipo"
                width: parent.width
                wrapMode: Text.WordWrap
                text: I18n.t("opciones.equipo_guia", I18n.lang)
                color: Colores.textoGuia
                font.family: Tipografia.familia
                font.pixelSize: Escala.fuente(22)
            }
            IndicadorCargando { objectName: "cargandoParametrosEquipo" }
            // Horizontal: cuatro columnas y la tarjeta de la máquina como una
            // celda más (dos filas en el alto del lienzo, sin desplazarse)
            Grid {
                id: rejilla
                columns: Escala.horizontal ? 4 : 2
                spacing: Escala.px(20)
                width: parent.width
                readonly property real anchoCelda: Escala.horizontal ? (width - spacing * 3) / 4 : (width - spacing) / 2
                Repeater {
                    // D9-3 (tanda 9): la lista la entrega el backend, ya filtrada por el
                    // perfil (sin Puerta ni Empaque con puertas simples)
                    model: Escala.horizontal ? control.grupos.filter(g => g !== "maquina").concat(["maquina"])
                                             : control.grupos.filter(g => g !== "maquina")
                    delegate: TarjetaGrupo {
                        required property string modelData
                        grupo: modelData
                        width: rejilla.anchoCelda
                    }
                }
            }
            TarjetaGrupo {
                grupo: "maquina"
                // horizontal: la de la máquina va dentro de la rejilla
                objectName: Escala.horizontal ? "recuadroMaquinaVertical" : "tarjeta_" + grupo
                visible: !Escala.horizontal
                width: parent.width
                height: Escala.px(160)
            }
        }
    }

    // ======================= submenú: lista de parámetros =======================
    component Fila: Rectangle {
        id: fila
        Accessible.role: Accessible.Button
        Accessible.name: fila.titulo
        property string titulo: ""
        property string subtitulo: ""
        property string valor: ""
        property bool chevron: true
        signal pulsada()
        width: parent ? parent.width : 0
        height: Escala.px(112)
        color: "transparent"
        Column {
            anchors.left: parent.left; anchors.leftMargin: Escala.px(12)
            anchors.verticalCenter: parent.verticalCenter
            // horizontal (dos columnas): el título pasa a dos líneas antes de
            // achicar la letra, con algo más de ancho que el valor
            width: parent.width * (Escala.horizontal ? 0.64 : 0.6)
            Text {
                width: parent.width
                wrapMode: Escala.horizontal ? Text.WordWrap : Text.NoWrap
                fontSizeMode: Escala.horizontal ? Text.FixedSize : Text.HorizontalFit
                minimumPixelSize: Escala.fuenteMinima
                text: fila.titulo
                color: Colores.textoPrimario
                font.family: Tipografia.familia
                font.pixelSize: Escala.fuente(26)
            }
            Text {
                width: parent.width
                visible: text !== ""
                wrapMode: Text.WordWrap
                text: fila.subtitulo
                color: Colores.textoGuia
                font.family: Tipografia.familia
                font.pixelSize: Escala.fuente(19)
            }
        }
        Text {
            anchors.right: parent.right; anchors.rightMargin: Escala.px(fila.chevron ? 52 : 12)
            anchors.verticalCenter: parent.verticalCenter
            horizontalAlignment: Text.AlignRight
            width: parent.width * (Escala.horizontal ? 0.3 : 0.36)
            // D8-5.4: sin recorte; dos líneas o letra menor dentro de la fila
            height: parent.height; verticalAlignment: Text.AlignVCenter
            wrapMode: Text.Wrap
            fontSizeMode: Text.Fit; minimumPixelSize: Escala.fuenteMinima
            text: fila.valor
            color: Colores.textoPrimario
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoBold
            font.pixelSize: Escala.fuente(26)
        }
        Text {
            visible: fila.chevron
            anchors.right: parent.right; anchors.rightMargin: Escala.px(16)
            anchors.verticalCenter: parent.verticalCenter
            text: "›"
            color: Colores.textoGuia
            font.pixelSize: Escala.fuente(40)
        }
        Rectangle {
            anchors.bottom: parent.bottom
            width: parent.width; height: 1
            color: Colores.bordeDivisor
        }
        MouseArea { anchors.fill: parent; anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height)); enabled: fila.chevron; onClicked: fila.pulsada() }
    }

    Item {
        id: vistaGrupo
        objectName: "vistaGrupoEquipo"
        opacity: control.grupo !== "" && control.grupo !== "maquina" ? 1 : 0
        visible: opacity > 0
        enabled: opacity > 0.99
        Behavior on opacity {
            enabled: !Movimiento.instantaneo
            NumberAnimation { duration: Movimiento.crossfadeMs; easing.type: Easing.InOutQuad }
        }
        anchors.top: bandaError.bottom; anchors.topMargin: Escala.px(8)
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom

        Text {
            id: tituloGrupo
            objectName: "tituloGrupoEquipo"
            width: parent.width
            text: control.grupo !== "" ? raiz.nombreGrupo(control.grupo) : ""
            color: Colores.textoPrimario
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoBold
            font.pixelSize: Escala.fuente(32)
        }
        Text {
            id: motivoGrupo
            objectName: "motivoGrupoEquipo"
            anchors.top: tituloGrupo.bottom
            width: parent.width
            visible: text !== ""
            wrapMode: Text.WordWrap
            text: raiz.textoMotivo()
            color: Colores.advertenciaTexto
            font.family: Tipografia.familia
            font.pixelSize: Escala.fuente(22)
        }
        // Horizontal: las filas en dos columnas (los submenús largos, como
        // Chaqueta, caben en el alto del lienzo)
        Grid {
            id: listaGrupo
            objectName: "listaParametrosEquipo"
            anchors.top: motivoGrupo.visible ? motivoGrupo.bottom : tituloGrupo.bottom
            anchors.topMargin: Escala.px(12)
            width: parent.width
            columns: Escala.horizontal ? 2 : 1
            columnSpacing: Escala.px(40)
            readonly property real anchoFila: Escala.horizontal ? (width - columnSpacing) / 2 : width

            IndicadorCargando { objectName: "cargandoGrupoEquipo" }

            // Impresora habilitada (P2, tanda 5): interruptor, en Impresión
            Rectangle {
                id: filaImpresora
                objectName: "filaImpresoraHabilitada"
                visible: control.grupo === "impresion"
                readonly property bool habilitado: raiz.edicionPermitida && control.impresoraConocida
                                                   && control.motivoParametro !== "rol"
                width: listaGrupo.anchoFila
                height: visible ? Escala.px(110) : 0
                color: "transparent"
                opacity: habilitado ? 1.0 : 0.5
                Column {
                    anchors.left: parent.left; anchors.leftMargin: Escala.px(12)
                    anchors.right: estadoImpresora.left; anchors.rightMargin: Escala.px(16)
                    anchors.verticalCenter: parent.verticalCenter
                    Text {
                        width: parent.width
                        fontSizeMode: Text.HorizontalFit; minimumPixelSize: Escala.fuenteMinima
                        text: I18n.t("opciones.equipo_impresora", I18n.lang)
                        color: Colores.textoPrimario
                        font.family: Tipografia.familia
                        font.pixelSize: Escala.fuente(26)
                    }
                    Text {
                        width: parent.width
                        wrapMode: Text.WordWrap
                        text: I18n.t("opciones.equipo_impresora_ayuda", I18n.lang)
                        color: Colores.textoGuia
                        font.family: Tipografia.familia
                        font.pixelSize: Escala.fuente(19)
                    }
                }
                Rectangle {
                    id: interruptor
                    objectName: "interruptorImpresora"
                    readonly property bool encendido: control.impresoraHabilitada
                    anchors.right: parent.right; anchors.rightMargin: Escala.px(16)
                    anchors.verticalCenter: parent.verticalCenter
                    width: Escala.px(112); height: Escala.px(60)
                    radius: height / 2
                    color: encendido ? Colores.accionPrimario : Colores.bordeDivisor
                    Rectangle {
                        width: parent.height - Escala.px(12); height: width
                        radius: width / 2
                        y: Escala.px(6)
                        x: interruptor.encendido ? parent.width - width - Escala.px(6) : Escala.px(6)
                        color: Colores.textoSobreAccion
                    }
                }
                Text {
                    id: estadoImpresora
                    objectName: "estadoImpresora"
                    anchors.right: interruptor.left; anchors.rightMargin: Escala.px(16)
                    anchors.verticalCenter: parent.verticalCenter
                    text: !control.impresoraConocida ? "—"
                          : I18n.t(control.impresoraHabilitada ? "opciones.equipo_si" : "opciones.equipo_no",
                                   I18n.lang)
                    color: Colores.textoSecundario
                    font.family: Tipografia.familia
                    font.pixelSize: Escala.fuente(24)
                }
                Rectangle {
                    anchors.bottom: parent.bottom
                    width: parent.width; height: 1
                    color: Colores.bordeDivisor
                }
                MouseArea {
                    Accessible.role: Accessible.CheckBox
                    Accessible.name: I18n.t("opciones.equipo_impresora", I18n.lang)
                    Accessible.checkable: true
                    Accessible.checked: control.impresoraHabilitada
                    anchors.fill: parent
                    anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height))   // tanda responsive: zona táctil mínima
                    enabled: filaImpresora.habilitado && !control.reiniciando
                    onClicked: raiz.pedirCambioImpresora(!control.impresoraHabilitada)
                }
            }

            // Ajuste 27-nov: tira de prueba para verificar una impresora nueva
            // o de otro modelo (logo, regla de 32 columnas y acentos)
            Rectangle {
                id: filaPruebaImpresora
                objectName: "filaPruebaImpresora"
                visible: control.grupo === "impresion"
                readonly property bool habilitado: raiz.edicionPermitida
                                                   && control.motivoParametro !== "rol"
                                                   && control.pruebaImpresora !== "enviando"
                width: listaGrupo.anchoFila
                height: visible ? Escala.px(110) : 0
                color: "transparent"
                Column {
                    anchors.left: parent.left; anchors.leftMargin: Escala.px(12)
                    anchors.right: botonPruebaImpresora.left; anchors.rightMargin: Escala.px(16)
                    anchors.verticalCenter: parent.verticalCenter
                    Text {
                        width: parent.width
                        fontSizeMode: Text.HorizontalFit; minimumPixelSize: Escala.fuenteMinima
                        text: I18n.t("opciones.equipo_prueba_impresora", I18n.lang)
                        color: Colores.textoPrimario
                        font.family: Tipografia.familia
                        font.pixelSize: Escala.fuente(26)
                    }
                    Text {
                        objectName: "resultadoPruebaImpresora"
                        width: parent.width
                        wrapMode: Text.WordWrap
                        text: I18n.t(control.pruebaImpresora === ""
                                     ? "opciones.equipo_prueba_ayuda"
                                     : "opciones.equipo_prueba_" + control.pruebaImpresora, I18n.lang)
                        color: control.pruebaImpresora === "" || control.pruebaImpresora === "enviando"
                               || control.pruebaImpresora === "impresa"
                               ? Colores.textoGuia : Colores.advertenciaTexto
                        font.family: Tipografia.familia
                        font.pixelSize: Escala.fuente(19)
                    }
                }
                BotonPildora {
                    id: botonPruebaImpresora
                    objectName: "botonPruebaImpresora"
                    anchors.right: parent.right; anchors.rightMargin: Escala.px(16)
                    anchors.verticalCenter: parent.verticalCenter
                    texto: I18n.t("opciones.equipo_prueba_boton", I18n.lang)
                    habilitado: filaPruebaImpresora.habilitado
                    onPulsado: control.imprimirPrueba()
                }
                Rectangle {
                    anchors.bottom: parent.bottom
                    width: parent.width; height: 1
                    color: Colores.bordeDivisor
                }
            }

            Repeater {
                // D9-4 (tanda 9): propiedad notificable; se reevalúa al guardar
                model: control.parametrosGrupo
                delegate: Fila {
                    id: filaParametro
                    required property var modelData
                    objectName: "paramEquipo_" + modelData.clave
                    width: listaGrupo.anchoFila
                    // guardándose: valor vigente, «Guardando…» y sin edición
                    readonly property bool guardando: raiz.pendiente("param:" + modelData.clave)
                    // aceptado sin relectura: el valor anterior ya no se muestra como vigente
                    readonly property bool sinConfirmar: control.sinConfirmar.indexOf(modelData.clave) >= 0
                    titulo: raiz.etiqueta(modelData.clave)
                    subtitulo: filaParametro.guardando ? I18n.t("opciones.guardando", I18n.lang)
                             : filaParametro.sinConfirmar ? I18n.t("opciones.cambio_sin_confirmar", I18n.lang)
                             : Unidades.version >= 0 && !modelData.solo_lectura
                               ? I18n.t("opciones.equipo_rango_defecto", I18n.lang,
                                        { min: raiz.textoP(modelData.min, modelData),
                                          max: raiz.textoP(modelData.max, modelData),
                                          defecto: raiz.textoP(modelData.defecto, modelData) })
                               : (modelData.ultima_modificacion
                                  ? I18n.t("opciones.equipo_atm_calibrada", I18n.lang,
                                           { fecha: raiz.fechaHora(modelData.ultima_modificacion.fecha),
                                             usuario: modelData.ultima_modificacion.usuario })
                                  : I18n.t("opciones.equipo_atm_sin_calibrar", I18n.lang))
                                 + " · " + I18n.t("opciones.equipo_atm_ayuda", I18n.lang)
                    valor: filaParametro.sinConfirmar ? "—"
                         : Unidades.version >= 0 ? raiz.textoP(modelData.valor, modelData) : ""
                    chevron: !modelData.solo_lectura && control.motivoParametro !== "rol" && !filaParametro.guardando
                    onPulsada: { Movimiento.registrarOrigen(filaParametro); ajuste.abrir(modelData) }
                }
            }
        }
    }

    // ===== Impresora habilitada: confirmación y reinicio del software (R11) =====
    // D11-1: con Cancelar no se guarda nada; al confirmar, el backend guarda la
    // bandera con auditoría y reinicia el software (rechazado en CICLO).
    property var _impresoraPendiente: null     // true/false a fijar, o null
    function pedirCambioImpresora(valor) {
        _impresoraPendiente = valor
        dialogoReinicioImpresora.abrir()
    }
    function confirmarCambioImpresora() {
        const v = _impresoraPendiente
        _impresoraPendiente = null
        if (v === null || v === undefined)
            return
        control.fijarImpresoraYReiniciar(v)
    }

    // ======================= Configuración de la máquina =======================
    // Cada cambio pide confirmación; el backend audita y decide (403/409).
    property var _cambioPendiente: null        // {tipo, valor, texto}
    function pedirCambio(tipo, valor, texto) {
        _cambioPendiente = { tipo: tipo, valor: valor, texto: texto }
        dialogoMaquina.abrir()
    }
    function aplicarCambio() {
        const c = _cambioPendiente
        _cambioPendiente = null
        if (!c)
            return
        if (c.tipo === "idioma")
            control.fijarIdioma(c.valor)
        else if (c.tipo === "tema")
            control.fijarTema(c.valor)
        else if (c.tipo === "temperatura")
            control.fijarUnidades(c.valor, control.unidadPresion)
        else if (c.tipo === "presion")
            control.fijarUnidades(control.unidadTemperatura, c.valor)
    }

    component Selector: Column {
        id: sel
        property string rotulo: ""
        property string tipo: ""
        property var opciones: []              // [{v, t}]
        property string elegida: ""
        property string motivo: ""             // "" = habilitado
        property string nota: ""
        // cambio optimista en vuelo: ya se ve el valor elegido; si el backend
        // lo rechaza vuelve al anterior con el motivo en la banda
        property bool guardando: false
        width: parent ? parent.width : 0
        spacing: Escala.px(8)
        Text {
            text: sel.rotulo
            color: Colores.textoPrimario
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoSemiBold
            font.pixelSize: Escala.fuente(26)
        }
        SelectorSegmentos {
            objectName: "selector_" + sel.tipo
            width: parent.width
            habilitado: sel.motivo === "" && sel.elegida !== ""
            valor: sel.opciones.findIndex(o => o.v === sel.elegida)
            opciones: sel.opciones.map((o, i) => ({ valor: i, etiqueta: o.t }))
            onElegido: (i) => {
                if (sel.opciones[i].v !== sel.elegida)
                    raiz.pedirCambio(sel.tipo, sel.opciones[i].v, sel.opciones[i].t)
            }
        }
        Text {
            objectName: "motivo_" + sel.tipo
            visible: text !== ""
            width: parent.width
            wrapMode: Text.WordWrap
            text: sel.motivo !== "" ? sel.motivo
                  : sel.guardando ? I18n.t("opciones.guardando", I18n.lang) : sel.nota
            color: sel.motivo !== "" ? Colores.advertenciaTexto : Colores.textoGuia
            font.family: Tipografia.familia
            font.pixelSize: Escala.fuente(20)
        }
    }

    component FilaLectura: Rectangle {
        id: lectura
        property string rotulo: ""
        property string valor: ""
        width: parent ? parent.width : 0
        height: Escala.px(84)
        color: "transparent"
        Text {
            anchors.left: parent.left; anchors.leftMargin: Escala.px(12)
            anchors.verticalCenter: parent.verticalCenter
            text: lectura.rotulo
            color: Colores.textoSecundario
            font.family: Tipografia.familia
            font.pixelSize: Escala.fuente(24)
        }
        Text {
            anchors.right: parent.right; anchors.rightMargin: Escala.px(12)
            anchors.verticalCenter: parent.verticalCenter
            text: lectura.valor !== "" ? lectura.valor : "—"
            color: Colores.textoPrimario
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoBold
            font.pixelSize: Escala.fuente(26)
        }
        Rectangle {
            anchors.bottom: parent.bottom
            width: parent.width; height: 1
            color: Colores.bordeDivisor
        }
    }

    Flickable {
        id: vistaMaquina
        objectName: "vistaMaquinaEquipo"
        opacity: control.grupo === "maquina" ? 1 : 0
        visible: opacity > 0
        enabled: control.grupo === "maquina"
        Behavior on opacity {
            enabled: !Movimiento.instantaneo
            NumberAnimation { duration: Movimiento.crossfadeMs; easing.type: Easing.InOutQuad }
        }
        anchors.top: bandaError.bottom; anchors.topMargin: Escala.px(8)
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        contentHeight: columnaMaquina.height
        clip: true
        Column {
            id: columnaMaquina
            width: parent.width
            spacing: Escala.px(24)
            Text {
                width: parent.width
                text: raiz.nombreGrupo("maquina")
                color: Colores.textoPrimario
                font.family: Tipografia.familia
                font.weight: Tipografia.pesoBold
                font.pixelSize: Escala.fuente(32)
            }
            IndicadorCargando { objectName: "cargandoMaquinaEquipo" }
            Selector {
                objectName: "idiomaEquipo"
                tipo: "idioma"
                rotulo: I18n.t("opciones.equipo_idioma", I18n.lang)
                opciones: [{ v: "es", t: "Español" }, { v: "en", t: "English" }]
                elegida: control.idioma
                guardando: raiz.pendiente("idioma")
                motivo: control.motivoIdioma === "rol" ? I18n.t("opciones.equipo_motivo_idioma_rol", I18n.lang) : ""
            }
            // Modo oscuro (OSC-02): mismos roles que el idioma; no va a la bitácora
            Selector {
                objectName: "temaEquipo"
                tipo: "tema"
                rotulo: I18n.t("opciones.equipo_tema", I18n.lang)
                opciones: [{ v: "claro", t: I18n.t("opciones.equipo_tema_claro", I18n.lang) },
                           { v: "oscuro", t: I18n.t("opciones.equipo_tema_oscuro", I18n.lang) }]
                elegida: control.tema
                motivo: control.motivoIdioma === "rol" ? I18n.t("opciones.equipo_motivo_tema_rol", I18n.lang) : ""
            }
            Selector {
                objectName: "unidadTemperatura"
                tipo: "temperatura"
                rotulo: I18n.t("opciones.equipo_unidad_temperatura", I18n.lang)
                opciones: [{ v: "C", t: "°C" }, { v: "F", t: "°F" }]
                elegida: control.unidadTemperatura
                guardando: raiz.pendiente("unidades")
                motivo: control.motivoUnidades === "rol" ? I18n.t("opciones.equipo_motivo_unidades_rol", I18n.lang)
                        : control.motivoUnidades === "ciclo" ? I18n.t("opciones.equipo_motivo_unidades_ciclo", I18n.lang) : ""
            }
            Selector {
                objectName: "unidadPresion"
                tipo: "presion"
                rotulo: I18n.t("opciones.equipo_unidad_presion", I18n.lang)
                opciones: [{ v: "kPa", t: "kPa" }, { v: "bar", t: "bar" }, { v: "mbar", t: "mbar" },
                           { v: "psi", t: "psi" }]
                elegida: control.unidadPresion
                guardando: raiz.pendiente("unidades")
                motivo: control.motivoUnidades === "rol" ? I18n.t("opciones.equipo_motivo_unidades_rol", I18n.lang)
                        : control.motivoUnidades === "ciclo" ? I18n.t("opciones.equipo_motivo_unidades_ciclo", I18n.lang) : ""
                nota: I18n.t("opciones.equipo_presion_nota", I18n.lang)
            }
            Column {
                width: parent.width
                FilaLectura {
                    objectName: "serieEquipo"
                    rotulo: I18n.t("opciones.equipo_serie", I18n.lang)
                    valor: control.numeroSerie
                }
                FilaLectura {
                    objectName: "modeloEquipo"
                    rotulo: I18n.t("opciones.equipo_modelo", I18n.lang)
                    valor: control.modelo
                }
                FilaLectura {
                    objectName: "serialEspecifikaEquipo"
                    visible: control.serialEspecifika !== ""
                    rotulo: I18n.t("equipo.serial_especifika", I18n.lang)
                    valor: control.serialEspecifika
                }
                Text {
                    width: parent.width
                    topPadding: Escala.px(8)
                    wrapMode: Text.WordWrap
                    text: I18n.t("opciones.equipo_perfil_ayuda", I18n.lang)
                    color: Colores.textoGuia
                    font.family: Tipografia.familia
                    font.pixelSize: Escala.fuente(20)
                }
            }
        }
    }

    DialogoConfirmacion {
        id: dialogoMaquina
        objectName: "dialogoMaquinaEquipo"
        mensaje: !raiz._cambioPendiente ? ""
                 : raiz._cambioPendiente.tipo === "idioma"
                   ? I18n.t("opciones.equipo_idioma_confirmar", I18n.lang, { opcion: raiz._cambioPendiente.texto })
                 : raiz._cambioPendiente.tipo === "tema"
                   ? I18n.t("opciones.equipo_tema_confirmar", I18n.lang, { opcion: raiz._cambioPendiente.texto })
                   : I18n.t("opciones.equipo_unidades_confirmar", I18n.lang,
                            { magnitud: I18n.t("opciones.equipo_magnitud_" + raiz._cambioPendiente.tipo, I18n.lang),
                              opcion: raiz._cambioPendiente.texto })
        textoConfirmar: I18n.t("acciones.confirmar", I18n.lang)
        textoCancelar: I18n.t("acciones.cancelar", I18n.lang)
        onConfirmado: raiz.aplicarCambio()
        onDescartado: raiz._cambioPendiente = null
    }

    DialogoConfirmacion {
        id: dialogoReinicioImpresora
        objectName: "dialogoReinicioImpresora"
        mensaje: I18n.t("opciones.equipo_reinicio_pregunta", I18n.lang) + "\n\n"
                 + I18n.t("opciones.equipo_reinicio_aviso", I18n.lang)
        textoConfirmar: I18n.t("opciones.equipo_reiniciar", I18n.lang)
        textoCancelar: I18n.t("acciones.cancelar", I18n.lang)
        onConfirmado: raiz.confirmarCambioImpresora()
        onDescartado: raiz._impresoraPendiente = null
    }

    // FASE 6: el cambio de impresora con reinicio está en vuelo (sin optimismo):
    // «Procesando…» / «Verificando…» y toques bloqueados hasta la respuesta.
    Rectangle {
        id: avisoProcesando
        objectName: "avisoProcesandoImpresora"
        visible: control.operacionEnCurso && !control.reiniciando
        anchors.fill: parent
        z: 199
        color: Colores.veloFuerte
        MouseArea { anchors.fill: parent }
        Text {
            anchors.centerIn: parent
            width: parent.width - Escala.px(160)
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            text: I18n.t(control.estadoDe("impresora_reinicio") === "verificando"
                         ? "operacion.verificando" : "operacion.procesando", I18n.lang)
            color: Colores.textoSobreAccion
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoBold
            font.pixelSize: Escala.fuente(36)
        }
    }

    // R11 (D11-1.5): el backend aceptó; el aviso queda hasta que el lanzador
    // cierre esta pantalla. Bloquea los toques mientras tanto.
    Rectangle {
        id: avisoReinicio
        objectName: "avisoReinicioSoftware"
        visible: control.reiniciando
        anchors.fill: parent
        z: 200
        color: Colores.veloFuerte
        MouseArea { anchors.fill: parent }
        Column {
            anchors.centerIn: parent
            width: parent.width - Escala.px(160)
            spacing: Escala.px(24)
            Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                text: I18n.t("opciones.equipo_reiniciando", I18n.lang)
                color: Colores.textoSobreAccion
                font.family: Tipografia.familia
                font.weight: Tipografia.pesoBold
                font.pixelSize: Escala.fuente(36)
            }
            Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                text: I18n.t("opciones.equipo_reinicio_aviso", I18n.lang)
                color: Colores.textoSobreAccion
                font.family: Tipografia.familia
                font.pixelSize: Escala.fuente(26)
            }
        }
    }

    // ======================= ventana de ajuste (igual a Parámetros del ciclo) =======================
    Rectangle {
        id: ajuste
        objectName: "ventanaAjusteEquipo"
        property var param: null
        property var nuevo: null
        property bool restablecer: false        // "Por defecto": POST .../reset
        property string unidadIngreso: ""
        property string errorIngreso: ""
        readonly property var ingresosPsi: param && raiz.convertible(param) && Unidades.presion === "psi"
            ? Unidades.ingresosPsi(param.unidad || "", param.clave, param.min, param.max, param.clase || "") : []
        Connections {
            target: Unidades
            function onCambiado() {
                if (ajuste.abierto && ajuste.nuevo !== null && raiz.convertible(ajuste.param)) {
                    ajuste.nuevo = null
                    ajuste.errorIngreso = I18n.t("opciones.err_unidades_cambiaron", I18n.lang)
                }
                if (ajuste.abierto && ajuste.param)
                    ajuste.unidadIngreso = Unidades.unidadIngreso(ajuste.param.unidad || "", ajuste.param.clave, ajuste.param.clase || "")
            }
        }
        // el parámetro abierto se está guardando: sin edición hasta la respuesta
        readonly property bool guardando: param !== null && raiz.pendiente("param:" + param.clave)
        readonly property bool editable: raiz.editable && param !== null && !param.solo_lectura && !guardando
        readonly property var valorEnEdicion: nuevo !== null ? nuevo : (param ? param.valor : null)
        readonly property bool cambiado: abierto && nuevo !== null && param !== null && nuevo !== param.valor
        // Asíncrono (paso 2, fase 2): la ventana queda abierta con «Guardando…»
        // y valor vigente; onCambioResuelto la cierra al aceptarse o muestra el
        // motivo del rechazo
        function guardar() {
            if (!cambiado || guardando)
                return
            errorIngreso = ""
            if (restablecer && nuevo === param.defecto)
                control.restablecer(param.clave)
            else
                control.guardar(param.clave, nuevo)
        }
        function abrir(p) {
            param = p; nuevo = null; errorIngreso = ""; restablecer = false
            unidadIngreso = raiz.convertible(p) ? Unidades.unidadIngreso(p.unidad || "", p.clave, p.clase || "") : ""
            if (ingresosPsi.length > 0 && ingresosPsi.indexOf(unidadIngreso) < 0)
                unidadIngreso = ingresosPsi[0]
            abierto = true
            compartidoAjuste.abrir(Movimiento.tomarOrigen())
        }
        function recibir(v) {
            errorIngreso = ""
            restablecer = false
            let interno = Number(v)
            if (raiz.convertible(param)) {
                interno = Unidades.aInterna(Number(v), param.unidad || "", param.clave, unidadIngreso, param.clase || "")
                if (interno === null || interno === undefined || isNaN(interno)) {
                    errorIngreso = I18n.t("opciones.err_conversion", I18n.lang)
                    return
                }
            }
            interno = param.tipo === "float" ? Math.round(interno * 100) / 100 : Math.round(interno)
            if ((param.min !== null && param.min !== undefined && interno < param.min)
                    || (param.max !== null && param.max !== undefined && interno > param.max)) {
                errorIngreso = I18n.t("opciones.rango_permitido", I18n.lang,
                                      { min: raiz.textoP(param.min, param), max: raiz.textoP(param.max, param),
                                        unidad: "" })
                return
            }
            nuevo = interno
        }
        function cerrar() {
            if (abierto) {
                abierto = false
                compartidoAjuste.cerrar()
            }
            if (raiz.teclado) raiz.teclado.cerrar()
        }
        // Movimiento (31-oct): la fila tocada se expande hasta la ventana de ajuste
        property bool abierto: false
        visible: abierto || compartidoAjuste.enCurso
        anchors.fill: parent
        color: "transparent"
        MouseArea { anchors.fill: parent; enabled: ajuste.abierto }            // modal
        Rectangle {
            anchors.fill: parent
            color: Colores.veloSuave
            opacity: compartidoAjuste.opacidadFondo
        }
        ElementoCompartido {
            id: compartidoAjuste
            objectName: "elementoCompartidoAjusteEquipo"
            anchors.fill: parent
            destino: tarjetaAjuste
            colorOrigen: Colores.fondoTarjeta
            radioOrigen: 0
            radioDestino: Escala.px(20)
        }
        Rectangle {
            id: tarjetaAjuste
            opacity: compartidoAjuste.opacidadContenido
            anchors.horizontalCenter: parent.horizontalCenter
            y: Escala.px(97 + 32 + 16)
            width: parent.width - Escala.px(40)
            // horizontal: a lo sumo el alto disponible, con desplazamiento si
            // la descripción no cabe (en vertical, el alto del contenido)
            height: Escala.horizontal ? Math.min(columnaAjuste.height + Escala.px(72), parent.height - y)
                                      : columnaAjuste.height + Escala.px(72)
            radius: Escala.px(20)
            color: Colores.fondoTarjeta
            Flickable {
                anchors.fill: parent
                contentHeight: columnaAjuste.height + Escala.px(72)
                interactive: contentHeight > height + 1
                boundsBehavior: Flickable.StopAtBounds
                clip: Escala.horizontal
            Column {
                id: columnaAjuste
                x: Escala.px(24); y: Escala.px(24)
                width: parent.width - Escala.px(48)
                spacing: Escala.px(18)
                Text {
                    text: ajuste.param ? raiz.etiqueta(ajuste.param.clave) : ""
                    font.family: Tipografia.familia; font.weight: Tipografia.pesoBold
                    font.pixelSize: Escala.fuente(30)
                    color: Colores.textoPrimario
                }
                Text {
                    text: I18n.t("opciones.secciones.parametros_sistema", I18n.lang).replace(/\n/g, " ")
                          + " · " + (ajuste.param ? raiz.nombreGrupo(ajuste.param.grupo) : "")
                    font.family: Tipografia.familia
                    font.pixelSize: Escala.fuente(22)
                    color: Colores.textoGuia
                }
                Row {
                    spacing: Escala.px(10)
                    Repeater {
                        model: ajuste.param ? [
                            { clave: "opciones.actual", valor: raiz.textoP(ajuste.param.valor, ajuste.param), toque: false },
                            { clave: "opciones.por_defecto", valor: raiz.textoP(ajuste.param.defecto, ajuste.param),
                              toque: ajuste.param.defecto !== null && ajuste.param.defecto !== ajuste.param.valor },
                            { clave: "opciones.minimo", valor: raiz.textoP(ajuste.param.min, ajuste.param), toque: false },
                            { clave: "opciones.maximo", valor: raiz.textoP(ajuste.param.max, ajuste.param), toque: false }
                        ] : []
                        delegate: Rectangle {
                            id: tarjetaValor
                            required property var modelData
                            width: (columnaAjuste.width - Escala.px(30)) / 4
                            height: Escala.px(110)
                            radius: Escala.px(12)
                            color: Colores.fondoSutil
                            border.color: modelData.toque && ajuste.editable ? Colores.accionPrimario : "transparent"
                            border.width: Escala.px(2)
                            Column {
                                anchors.centerIn: parent
                                Text {
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    text: I18n.t(tarjetaValor.modelData.clave, I18n.lang)
                                    font.family: Tipografia.familia
                                    font.pixelSize: Escala.fuente(18)
                                    color: Colores.textoGuia
                                }
                                Text {
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    text: tarjetaValor.modelData.valor
                                    font.family: Tipografia.familia; font.weight: Tipografia.pesoBold
                                    font.pixelSize: Escala.fuente(26)
                                    color: Colores.textoPrimario
                                }
                            }
                            MouseArea {
                                Accessible.role: Accessible.Button
                                Accessible.name: I18n.t(tarjetaValor.modelData.clave, I18n.lang)
                                anchors.fill: parent
                                anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height))   // tanda responsive: zona táctil mínima
                                enabled: tarjetaValor.modelData.toque && ajuste.editable
                                onClicked: { ajuste.nuevo = ajuste.param.defecto; ajuste.restablecer = true }
                            }
                        }
                    }
                }
                Rectangle {
                    objectName: "campoNuevoValorEquipo"
                    // RV-38 (revisión visual, 19-nov): ver campoNuevoValor de
                    // OpcionesParametrosCiclo.qml (blanco en oscuro)
                    color: Colores.fondoCampo
                    width: parent.width
                    height: Escala.px(88)
                    radius: Escala.px(12)
                    border.color: Colores.bordeCampo
                    border.width: Escala.px(2)
                    opacity: ajuste.editable ? 1 : 0.4
                    Text {
                        anchors.fill: parent; anchors.leftMargin: Escala.px(20)
                        verticalAlignment: Text.AlignVCenter
                        text: ajuste.nuevo !== null ? raiz.textoP(ajuste.nuevo, ajuste.param)
                                                    : I18n.t("opciones.toque_nuevo_valor", I18n.lang)
                        color: ajuste.nuevo !== null ? Colores.textoPrimario : Colores.textoGuia
                        font.family: Tipografia.familia
                        font.pixelSize: Escala.fuente(26)
                    }
                    MouseArea {
                        Accessible.role: Accessible.Button
                        Accessible.name: I18n.t("opciones.toque_nuevo_valor", I18n.lang)
                        anchors.fill: parent
                        anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height))   // tanda responsive: zona táctil mínima
                        enabled: ajuste.editable && raiz.teclado !== null
                        onClicked: raiz.convertible(ajuste.param)
                            ? raiz.teclado.abrirNumerico(
                                raiz.etiqueta(ajuste.param.clave),
                                Unidades.simboloIngreso(ajuste.unidadIngreso),
                                Unidades.aMostrarEn(ajuste.valorEnEdicion, ajuste.param.unidad || "", ajuste.param.clave,
                                                    ajuste.unidadIngreso, ajuste.param.clase || ""),
                                -1e9, 1e9, 2, (v) => ajuste.recibir(v))
                            : raiz.teclado.abrirNumerico(
                                raiz.etiqueta(ajuste.param.clave), ajuste.param.unidad,
                                ajuste.valorEnEdicion, ajuste.param.min, ajuste.param.max,
                                ajuste.param.tipo === "float" ? 1 : 0, (v) => ajuste.recibir(v))
                    }
                }
                Row {
                    objectName: "selectorIngresoPsiEquipo"
                    visible: ajuste.ingresosPsi.length > 1
                    spacing: Escala.px(10)
                    Repeater {
                        model: ajuste.ingresosPsi
                        delegate: BotonFormulario {
                            required property var modelData
                            texto: String(modelData)
                            primario: ajuste.unidadIngreso === modelData
                            onPulsado: ajuste.unidadIngreso = modelData
                        }
                    }
                }
                Text {
                    objectName: "errorIngresoEquipo"
                    visible: ajuste.errorIngreso !== ""
                    width: parent.width
                    wrapMode: Text.WordWrap
                    text: ajuste.errorIngreso
                    color: Colores.peligroTexto
                    font.family: Tipografia.familia
                    font.pixelSize: Escala.fuente(22)
                }
                Text {
                    visible: ajuste.param !== null
                    text: ajuste.param ? I18n.t("opciones.rango_permitido", I18n.lang,
                                                { min: raiz.textoP(ajuste.param.min, ajuste.param),
                                                  max: raiz.textoP(ajuste.param.max, ajuste.param),
                                                  unidad: "" }) : ""
                    font.family: Tipografia.familia
                    font.pixelSize: Escala.fuente(20)
                    color: Colores.textoGuia
                }
                Text {
                    objectName: "rangoEfectivoEquipo"
                    visible: raiz.tieneRangoEfectivo(ajuste.param)
                    width: parent.width
                    wrapMode: Text.WordWrap
                    text: visible ? I18n.t("opciones.equipo_rango_efectivo", I18n.lang,
                                           { min: raiz.textoP(ajuste.param.min_efectivo, ajuste.param),
                                             max: raiz.textoP(ajuste.param.max_efectivo, ajuste.param) }) : ""
                    font.family: Tipografia.familia; font.weight: Tipografia.pesoBold
                    font.pixelSize: Escala.fuente(20)
                    color: Colores.textoPrimario
                }
                Rectangle { width: parent.width; height: 1; color: Colores.bordeDivisor }
                Text {
                    objectName: "descripcionAjusteEquipo"
                    visible: text !== ""
                    width: parent.width
                    wrapMode: Text.WordWrap
                    text: ajuste.param ? raiz.descripcion(ajuste.param.clave) : ""
                    font.family: Tipografia.familia
                    font.pixelSize: Escala.fuente(22)
                    color: Colores.textoPrimario
                }
                Text {
                    objectName: "modificacionAjusteEquipo"
                    width: parent.width
                    wrapMode: Text.WordWrap
                    text: raiz.textoModificacion(ajuste.param ? ajuste.param.ultima_modificacion : null)
                    font.family: Tipografia.familia
                    font.pixelSize: Escala.fuente(20)
                    color: Colores.textoSecundario
                }
            }
            }
        }
    }

    // Cancelar / Por defecto / Guardar: franja superior (el teclado sube desde abajo)
    Rectangle {
        id: accionesAjuste
        objectName: "accionesAjusteEquipo"
        visible: ajuste.abierto
        z: 5
        anchors.left: parent.left; anchors.right: parent.right
        anchors.top: parent.top
        height: Escala.px(97 + 32)
        color: Colores.fondoTarjeta
        Row {
            anchors.centerIn: parent
            spacing: Escala.px(16)
            readonly property real anchoBoton: (accionesAjuste.width - Escala.px(40) - 2 * spacing) / 3
            BotonFormulario {
                objectName: "cancelarAjusteEquipo"
                width: parent.anchoBoton
                texto: I18n.t("acciones.cancelar", I18n.lang)
                habilitado: !ajuste.guardando
                onPulsado: ajuste.cerrar()
            }
            BotonFormulario {
                objectName: "defectoAjusteEquipo"
                width: parent.anchoBoton
                texto: I18n.t("opciones.por_defecto", I18n.lang)
                habilitado: ajuste.editable && ajuste.param !== null && ajuste.param.defecto !== null
                            && ajuste.param.defecto !== undefined && ajuste.valorEnEdicion !== ajuste.param.defecto
                onPulsado: { ajuste.nuevo = ajuste.param.defecto; ajuste.restablecer = true }
            }
            BotonFormulario {
                objectName: "guardarAjusteEquipo"
                width: parent.anchoBoton
                texto: ajuste.guardando ? I18n.t("opciones.guardando", I18n.lang)
                                        : I18n.t("acciones.guardar", I18n.lang)
                primario: true
                habilitado: ajuste.editable && ajuste.cambiado
                onPulsado: ajuste.guardar()
            }
        }
    }

    DialogoConfirmacion {
        id: dialogoGuardarAjuste
        objectName: "dialogoGuardarAjusteEquipo"
        mensaje: I18n.t("opciones.guardar_parametro_pregunta", I18n.lang)
        textoConfirmar: I18n.t("acciones.guardar", I18n.lang)
        textoCancelar: I18n.t("opciones.descartar_cambios", I18n.lang)
        onConfirmado: ajuste.guardar()
        onDescartado: ajuste.cerrar()
    }
}
