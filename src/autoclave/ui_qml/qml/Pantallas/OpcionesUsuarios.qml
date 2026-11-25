pragma ComponentBehavior: Bound
import QtQuick
import Tema
import Autoclave.Controllers
import "../Componentes"
import Autoclave.I18n

// OPCIONES › Usuarios (O2b, tanda 6; mockup 6 aprobado). Pestañas Usuarios /
// Operadores. Usuarios: nombre, rol, último ingreso y chip Activo/Desactivado;
// para el seleccionado, "Restablecer contraseña" y "Desactivar" (o Reactivar),
// y "+ Nuevo usuario" (abre la pantalla existente). Operadores: lista con
// agregar y desactivar. Nadie se desactiva a sí mismo ni deja el equipo sin
// un ingeniero activo (lo impone el backend).
// T30-03 (tanda 30): "Cambiar rol" (elegir el rol y confirmar) y "Eliminar"
// (confirmar; sale de la lista sin borrarse de la base, sin deshacer) para el
// seleccionado, con las mismas reglas; "Cambiar mi contraseña", visible y
// habilitado para todos los roles, emite cambiarMiClavePulsado (Main.qml abre
// CambioClave en modo voluntario).
// Decisión 1.9: el técnico ve los controles deshabilitados, con el motivo.
Item {
    id: raiz
    objectName: "opcionesUsuarios"

    property QtObject teclado: null
    property string rol: ""
    property string usuarioActual: ""
    property string pestana: "usuarios"          // "usuarios" | "operadores"
    property string seleccionado: ""
    readonly property bool cambiosPendientes: false

    signal nuevoUsuarioPulsado()
    signal cambiarMiClavePulsado()     // T30-03: cambiar la propia contraseña

    UsuariosController {
        id: control
        objectName: "usuariosController"
        rol: raiz.rol
        usuarioActual: raiz.usuarioActual
    }
    readonly property alias controlador: control
    Component.onCompleted: control.cargar()

    readonly property var filaSeleccionada: {
        const l = control.usuarios
        for (let i = 0; i < l.length; ++i)
            if (l[i].usuario === raiz.seleccionado) return l[i]
        return null
    }
    // D9-4 (tanda 9): motivoSobre() es una llamada; se leen antes `usuarios` y
    // `motivo` para que el enlace se reevalúe al recargar la lista y al
    // cambiar el rol o el usuario de la sesión (permisosChanged)
    readonly property string motivoSeleccionado: control.usuarios.length >= 0
                                                 && control.motivo !== null
                                                 && raiz.seleccionado !== ""
                                                 ? control.motivoSobre(raiz.seleccionado) : control.motivo
    function etiquetaRol(r) {
        const k = "roles." + r
        return I18n.existe(k, I18n.lang) ? I18n.t(k, I18n.lang) : r
    }

    // AJUSTES 2026-11-02 (paso 2, fase 1): envíos sin bloquear la pantalla.
    // `pendientes` (clave -> "enviando"/"verificando"): mientras una acción
    // está pendiente se muestra «Guardando…» y esa acción queda bloqueada.
    function pendiente(clave) { return control.pendientes[clave] !== undefined }

    // contraseña temporal: dos pasos con el teclado (oculto), en modo acción
    // (TEC-ACC: el callback abre otro teclado y luego el diálogo)
    property string _claveTemporal: ""
    function pedirClave() {
        if (!raiz.teclado) return
        raiz.teclado.abrirAlfanumericoAccion(I18n.t("gestion_usuarios.clave_temporal", I18n.lang), "", 64, true,
            (t) => {
                raiz._claveTemporal = t
                raiz.teclado.abrirAlfanumericoAccion(I18n.t("gestion_usuarios.clave_confirmar", I18n.lang),
                                                     "", 64, true, (c) => {
                    raiz._confirmacion = c
                    confirmarClave.abrir()
                })
            })
    }
    property string _confirmacion: ""

    // T30-03: cambiar el rol (elegir y confirmar) y eliminar
    property string _rolNuevo: ""
    readonly property var rolesDestino: control.usuarios.length >= 0 && control.motivo !== null
                                        && raiz.seleccionado !== ""
                                        ? control.rolesDestino(raiz.seleccionado) : []
    readonly property bool seleccionGestionable: raiz.filaSeleccionada !== null
                                                 && raiz.motivoSeleccionado === ""
                                                 && raiz.filaSeleccionada.cuentaSistema !== true
    Connections {
        target: control
        // el eliminado sale de la lista: nada queda seleccionado
        function onCambioResuelto(clave, aceptado, mensaje) {
            if (aceptado && clave === "eliminar:" + raiz.seleccionado)
                raiz.seleccionado = ""
        }
    }

    component Boton: Rectangle {
        id: boton
        Accessible.role: Accessible.Button
        Accessible.name: boton.texto
        property string texto: ""
        property bool habilitado: true
        property bool secundario: false
        signal pulsado()
        height: Escala.px(88)
        radius: Escala.px(12)
        color: secundario ? Colores.fondoSutil : Colores.accionPrimario
        border.width: secundario ? Escala.px(1) : 0
        border.color: Colores.bordeCampo
        opacity: habilitado ? 1.0 : 0.4
        Text {
            anchors.centerIn: parent
            width: parent.width - Escala.px(16)
            horizontalAlignment: Text.AlignHCenter
            fontSizeMode: Text.HorizontalFit; minimumPixelSize: Escala.fuenteMinima
            text: boton.texto
            color: boton.secundario ? Colores.textoPrimario : Colores.textoSobreAccion
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoSemiBold
            font.pixelSize: Escala.fuente(26)
        }
        MouseArea { anchors.fill: parent; anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height)); enabled: boton.habilitado; onClicked: boton.pulsado() }
    }

    component Chip: Rectangle {
        id: chip
        property bool activo: true
        width: textoChip.implicitWidth + Escala.px(28)
        height: Escala.px(44)
        radius: height / 2
        color: activo ? Colores.accionFondoTenue : Colores.fondoSutil
        Text {
            id: textoChip
            anchors.centerIn: parent
            text: chip.activo ? I18n.t("gestion_usuarios.activo", I18n.lang)
                              : I18n.t("gestion_usuarios.desactivado", I18n.lang)
            color: chip.activo ? Colores.menuVerdeTexto : Colores.textoSecundario
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoSemiBold
            font.pixelSize: Escala.fuente(20)
        }
    }

    Column {
        id: cabeza
        width: parent.width
        spacing: Escala.px(12)

        // pestañas
        Row {
            width: parent.width
            Repeater {
                model: ["usuarios", "operadores"]
                delegate: Rectangle {
                    id: pes
                    required property string modelData
                    objectName: "pestana_" + modelData
                    Accessible.role: Accessible.PageTab
                    Accessible.name: pes.modelData === "usuarios" ? I18n.t("gestion_usuarios.pestana_usuarios", I18n.lang)
                                                                  : I18n.t("gestion_usuarios.pestana_operadores", I18n.lang)
                    readonly property bool activa: raiz.pestana === modelData
                    width: cabeza.width / 2; height: Escala.px(84)
                    radius: Escala.px(10)
                    color: activa ? Colores.accionPrimario : Colores.fondoSutil
                    Text {
                        anchors.centerIn: parent
                        text: pes.modelData === "usuarios" ? I18n.t("gestion_usuarios.pestana_usuarios", I18n.lang)
                                                           : I18n.t("gestion_usuarios.pestana_operadores", I18n.lang)
                        color: pes.activa ? Colores.textoSobreAccion : Colores.textoPrimario
                        font.family: Tipografia.familia
                        font.weight: Tipografia.pesoSemiBold
                        font.pixelSize: Escala.fuente(26)
                    }
                    MouseArea { anchors.fill: parent; anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height)); onClicked: raiz.pestana = pes.modelData }
                }
            }
        }

        Rectangle {
            objectName: "avisoMotivoUsuarios"
            visible: control.motivo !== ""
            width: parent.width; height: visible ? Escala.px(72) : 0
            radius: Escala.px(12)
            color: Colores.advertenciaFondo
            Text {
                anchors.fill: parent; anchors.margins: Escala.px(16)
                verticalAlignment: Text.AlignVCenter
                wrapMode: Text.WordWrap
                text: I18n.t("gestion_usuarios.motivo_rol", I18n.lang)
                color: Colores.advertenciaTexto
                font.family: Tipografia.familia
                font.weight: Tipografia.pesoSemiBold
                font.pixelSize: Escala.fuente(22)
            }
        }

        Rectangle {
            objectName: "errorUsuarios"
            Accessible.role: Accessible.Button
            Accessible.name: I18n.t("acciones.cerrar", I18n.lang)
            visible: control.mensaje !== ""
            width: parent.width; height: visible ? Escala.px(72) : 0
            radius: Escala.px(12)
            color: Colores.peligroFondo
            Text {
                anchors.fill: parent; anchors.margins: Escala.px(16)
                verticalAlignment: Text.AlignVCenter
                wrapMode: Text.WordWrap
                fontSizeMode: Text.Fit; minimumPixelSize: Escala.fuenteMinima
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

        Text {
            objectName: "cargandoUsuarios"
            visible: control.cargando
            width: parent.width
            text: I18n.t("opciones.cargando", I18n.lang)
            color: Colores.textoGuia
            font.family: Tipografia.familia
            font.pixelSize: Escala.fuente(20)
        }

        Text {
            objectName: "notaUsuarios"
            width: parent.width
            wrapMode: Text.WordWrap
            text: I18n.t("gestion_usuarios.nota", I18n.lang)
            color: Colores.textoGuia
            font.family: Tipografia.familia
            font.pixelSize: Escala.fuente(20)
        }
    }

    // ======================= pestaña Usuarios =======================
    Item {
        visible: raiz.pestana === "usuarios"
        anchors.top: cabeza.bottom; anchors.topMargin: Escala.px(12)
        anchors.bottom: parent.bottom
        width: parent.width

        // Horizontal: la lista a la izquierda, a todo el alto, y las acciones
        // en una columna a la derecha
        ListView {
            id: listaUsuarios
            objectName: "listaUsuarios"
            anchors.top: parent.top
            anchors.bottom: Escala.horizontal ? parent.bottom : accionesUsuario.top
            anchors.bottomMargin: Escala.horizontal ? 0 : Escala.px(12)
            width: Escala.horizontal ? parent.width - accionesUsuario.width - Escala.px(24) : parent.width
            clip: true
            spacing: Escala.px(6)
            model: control.usuarios
            delegate: Rectangle {
                id: filaU
                required property var modelData
                objectName: "filaUsuario_" + modelData.usuario
                Accessible.role: Accessible.ListItem
                Accessible.name: filaU.modelData.nombre + "  ·  " + filaU.modelData.usuario
                Accessible.selectable: true
                Accessible.selected: filaU.sel
                readonly property bool sel: raiz.seleccionado === modelData.usuario
                width: listaUsuarios.width; height: Escala.px(108)
                radius: Escala.px(12)
                color: sel ? Colores.accionFondoTenue : Colores.fondoSutil
                border.width: sel ? Escala.px(2) : 0
                border.color: Colores.accionPrimario
                Column {
                    anchors.left: parent.left; anchors.leftMargin: Escala.px(20)
                    anchors.right: chipU.left; anchors.rightMargin: Escala.px(12)
                    anchors.verticalCenter: parent.verticalCenter
                    Text {
                        width: parent.width; fontSizeMode: Text.HorizontalFit; minimumPixelSize: Escala.fuenteMinima
                        text: filaU.modelData.nombre + "  ·  " + filaU.modelData.usuario
                        color: Colores.textoPrimario
                        font.family: Tipografia.familia
                        font.weight: Tipografia.pesoBold
                        font.pixelSize: Escala.fuente(26)
                    }
                    Text {
                        width: parent.width; fontSizeMode: Text.HorizontalFit; minimumPixelSize: Escala.fuenteMinima
                        text: raiz.etiquetaRol(filaU.modelData.rol) + "  ·  "
                              + I18n.t("gestion_usuarios.ultimo_ingreso", I18n.lang) + ": "
                              + (filaU.modelData.ultimoIngreso !== "" ? filaU.modelData.ultimoIngreso
                                                                      : I18n.t("gestion_usuarios.nunca", I18n.lang))
                        color: Colores.textoSecundario
                        font.family: Tipografia.familia
                        font.pixelSize: Escala.fuente(21)
                    }
                }
                Chip {
                    id: chipU
                    anchors.right: parent.right; anchors.rightMargin: Escala.px(20)
                    anchors.verticalCenter: parent.verticalCenter
                    activo: filaU.modelData.activo
                }
                MouseArea { anchors.fill: parent; anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height)); onClicked: raiz.seleccionado = filaU.modelData.usuario }
            }
        }

        Column {
            id: accionesUsuario
            anchors.bottom: Escala.horizontal ? undefined : parent.bottom
            anchors.top: Escala.horizontal ? parent.top : undefined
            x: Escala.horizontal ? parent.width - width : 0
            width: Escala.horizontal ? Math.round(parent.width * 0.5) : parent.width
            spacing: Escala.px(10)

            Text {
                objectName: "motivoSeleccionado"
                visible: raiz.seleccionado !== "" && raiz.motivoSeleccionado !== ""
                         && raiz.motivoSeleccionado !== "rol"
                width: parent.width
                wrapMode: Text.WordWrap
                text: raiz.motivoSeleccionado === "propio" ? I18n.t("gestion_usuarios.motivo_propio", I18n.lang)
                                                           : I18n.t("gestion_usuarios.motivo_rol_objetivo", I18n.lang)
                color: Colores.advertenciaTexto
                font.family: Tipografia.familia
                font.pixelSize: Escala.fuente(21)
            }
            // U11 (tanda 11, D11-6): cuenta del sistema (Admin, Ingeniero)
            Text {
                objectName: "motivoCuentaSistema"
                visible: raiz.filaSeleccionada !== null && raiz.filaSeleccionada.cuentaSistema === true
                width: parent.width
                wrapMode: Text.WordWrap
                text: I18n.t("gestion_usuarios.motivo_cuenta_sistema", I18n.lang)
                color: Colores.advertenciaTexto
                font.family: Tipografia.familia
                font.pixelSize: Escala.fuente(21)
            }
            // cambio de activo en curso (se muestra ya el valor nuevo)
            Text {
                objectName: "guardandoActivoUsuario"
                visible: raiz.seleccionado !== "" && raiz.pendiente("usuario:" + raiz.seleccionado)
                width: parent.width
                text: I18n.t("opciones.guardando", I18n.lang)
                color: Colores.textoGuia
                font.family: Tipografia.familia
                font.pixelSize: Escala.fuente(21)
            }
            Row {
                width: parent.width
                spacing: Escala.px(12)
                Boton {
                    objectName: "botonRestablecerClave"
                    width: (parent.width - Escala.px(12)) / 2
                    secundario: true
                    texto: raiz.pendiente("clave:" + raiz.seleccionado)
                           ? I18n.t("opciones.guardando", I18n.lang)
                           : I18n.t("gestion_usuarios.restablecer", I18n.lang)
                    habilitado: raiz.filaSeleccionada !== null && raiz.motivoSeleccionado === ""
                                && raiz.teclado !== null && !raiz.pendiente("clave:" + raiz.seleccionado)
                    onPulsado: { raiz._claveTemporal = ""; raiz._confirmacion = ""; raiz.pedirClave() }
                }
                Boton {
                    objectName: "botonActivoUsuario"
                    width: (parent.width - Escala.px(12)) / 2
                    secundario: true
                    texto: raiz.filaSeleccionada && !raiz.filaSeleccionada.activo
                           ? I18n.t("gestion_usuarios.reactivar", I18n.lang)
                           : I18n.t("gestion_usuarios.desactivar", I18n.lang)
                    // una cuenta del sistema no se desactiva (sí se reactiva si una base
                    // antigua la trajo inactiva)
                    habilitado: raiz.filaSeleccionada !== null && raiz.motivoSeleccionado === ""
                                && !(raiz.filaSeleccionada.cuentaSistema === true
                                     && raiz.filaSeleccionada.activo)
                    onPulsado: confirmarActivo.abrir()
                }
            }
            Row {
                width: parent.width
                spacing: Escala.px(12)
                Boton {
                    objectName: "botonCambiarRol"
                    width: (parent.width - Escala.px(12)) / 2
                    secundario: true
                    texto: raiz.pendiente("rol:" + raiz.seleccionado)
                           ? I18n.t("opciones.guardando", I18n.lang)
                           : I18n.t("usuarios_cuenta.cambiar_rol", I18n.lang)
                    habilitado: raiz.seleccionGestionable && raiz.rolesDestino.length > 0
                                && !raiz.pendiente("rol:" + raiz.seleccionado)
                    onPulsado: { raiz._rolNuevo = ""; elegirRol.visible = true }
                }
                Boton {
                    objectName: "botonEliminarUsuario"
                    width: (parent.width - Escala.px(12)) / 2
                    secundario: true
                    texto: raiz.pendiente("eliminar:" + raiz.seleccionado)
                           ? I18n.t("opciones.guardando", I18n.lang)
                           : I18n.t("usuarios_cuenta.eliminar", I18n.lang)
                    habilitado: raiz.seleccionGestionable
                                && !raiz.pendiente("eliminar:" + raiz.seleccionado)
                    onPulsado: confirmarEliminar.abrir()
                }
            }
            Row {
                width: parent.width
                spacing: Escala.px(12)
                Boton {
                    objectName: "botonNuevoUsuario"
                    width: (parent.width - Escala.px(12)) / 2
                    texto: I18n.t("gestion_usuarios.nuevo", I18n.lang)
                    habilitado: control.motivo === ""
                    onPulsado: raiz.nuevoUsuarioPulsado()
                }
                // T30-03: para todos los roles (también el técnico)
                Boton {
                    objectName: "botonCambiarMiClave"
                    width: (parent.width - Escala.px(12)) / 2
                    texto: I18n.t("usuarios_cuenta.mi_clave", I18n.lang)
                    onPulsado: raiz.cambiarMiClavePulsado()
                }
            }
        }
    }

    // ======================= pestaña Operadores =======================
    Item {
        visible: raiz.pestana === "operadores"
        anchors.top: cabeza.bottom; anchors.topMargin: Escala.px(12)
        anchors.bottom: parent.bottom
        width: parent.width

        ListView {
            id: listaOperadores
            objectName: "listaOperadores"
            anchors.top: parent.top
            anchors.bottom: botonAgregarOperador.top; anchors.bottomMargin: Escala.px(12)
            width: parent.width
            clip: true
            spacing: Escala.px(6)
            model: control.operadores
            delegate: Rectangle {
                id: filaO
                required property var modelData
                objectName: "filaOperador_" + modelData.id
                width: listaOperadores.width; height: Escala.px(96)
                radius: Escala.px(12)
                color: Colores.fondoSutil
                Text {
                    anchors.left: parent.left; anchors.leftMargin: Escala.px(20)
                    anchors.right: chipO.left; anchors.rightMargin: Escala.px(12)
                    anchors.verticalCenter: parent.verticalCenter
                    // D8-5.4: sin recorte; dos líneas o letra menor dentro de la fila
                    height: parent.height; verticalAlignment: Text.AlignVCenter
                    wrapMode: Text.Wrap
                    fontSizeMode: Text.Fit; minimumPixelSize: Escala.fuenteMinima
                    text: filaO.modelData.nombre
                    color: Colores.textoPrimario
                    font.family: Tipografia.familia
                    font.weight: Tipografia.pesoBold
                    font.pixelSize: Escala.fuente(26)
                }
                Chip {
                    id: chipO
                    anchors.right: botonO.left; anchors.rightMargin: Escala.px(12)
                    anchors.verticalCenter: parent.verticalCenter
                    activo: filaO.modelData.activo
                }
                Boton {
                    id: botonO
                    objectName: "botonActivoOperador_" + filaO.modelData.id
                    anchors.right: parent.right; anchors.rightMargin: Escala.px(12)
                    anchors.verticalCenter: parent.verticalCenter
                    width: Escala.px(240); height: Escala.px(72)
                    secundario: true
                    texto: filaO.modelData.activo ? I18n.t("gestion_usuarios.desactivar", I18n.lang)
                                                  : I18n.t("gestion_usuarios.reactivar", I18n.lang)
                    habilitado: control.motivo === ""
                    onPulsado: control.fijarActivoOperador(filaO.modelData.id, !filaO.modelData.activo)
                }
            }
        }
        Text {
            visible: control.operadores.length === 0
            anchors.centerIn: listaOperadores
            text: I18n.t("gestion_usuarios.sin_operadores", I18n.lang)
            color: Colores.textoGuia
            font.family: Tipografia.familia
            font.pixelSize: Escala.fuente(26)
        }
        Boton {
            id: botonAgregarOperador
            objectName: "botonAgregarOperador"
            anchors.bottom: parent.bottom
            width: parent.width
            texto: raiz.pendiente("nuevo_operador") ? I18n.t("opciones.guardando", I18n.lang)
                                                     : I18n.t("gestion_usuarios.agregar_operador", I18n.lang)
            habilitado: control.motivo === "" && raiz.teclado !== null && !raiz.pendiente("nuevo_operador")
            // modo acción: una sola entrega al Confirmar (TEC-ACC)
            onPulsado: raiz.teclado.abrirAlfanumericoAccion(I18n.t("gestion_usuarios.nombre_operador", I18n.lang),
                                                            "", 40, false, (t) => control.agregarOperador(t))
        }
    }

    DialogoConfirmacion {
        id: confirmarActivo
        objectName: "confirmarActivoUsuario"
        mensaje: raiz.filaSeleccionada === null ? ""
                 : I18n.t(raiz.filaSeleccionada.activo ? "gestion_usuarios.confirmar_desactivar"
                                                       : "gestion_usuarios.confirmar_reactivar",
                          I18n.lang, { usuario: raiz.seleccionado })
        textoConfirmar: raiz.filaSeleccionada && !raiz.filaSeleccionada.activo
                        ? I18n.t("gestion_usuarios.reactivar", I18n.lang)
                        : I18n.t("gestion_usuarios.desactivar", I18n.lang)
        textoCancelar: I18n.t("acciones.cancelar", I18n.lang)
        onConfirmado: {
            cerrar()
            if (raiz.filaSeleccionada)
                control.fijarActivo(raiz.seleccionado, !raiz.filaSeleccionada.activo)
        }
    }
    DialogoConfirmacion {
        id: confirmarClave
        objectName: "confirmarRestablecerClave"
        mensaje: I18n.t("gestion_usuarios.confirmar_restablecer", I18n.lang, { usuario: raiz.seleccionado })
        textoConfirmar: I18n.t("gestion_usuarios.restablecer", I18n.lang)
        textoCancelar: I18n.t("acciones.cancelar", I18n.lang)
        onConfirmado: {
            cerrar()
            control.restablecer(raiz.seleccionado, raiz._claveTemporal, raiz._confirmacion)
            raiz._claveTemporal = ""; raiz._confirmacion = ""
        }
        onDescartado: { raiz._claveTemporal = ""; raiz._confirmacion = "" }
    }

    // T30-03: elegir el rol nuevo (luego se confirma con confirmarRol)
    Item {
        id: elegirRol
        objectName: "elegirRol"
        anchors.fill: parent
        visible: false
        z: 100
        Rectangle {
            anchors.fill: parent
            color: Colores.velo
            Accessible.role: Accessible.Button
            Accessible.name: I18n.t("acciones.cerrar", I18n.lang)
            MouseArea { anchors.fill: parent; anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height)); onClicked: elegirRol.visible = false }
        }
        Rectangle {
            id: panelRol
            width: parent.width - Escala.px(160)
            height: columnaRol.implicitHeight + Escala.px(96)
            anchors.centerIn: parent
            radius: Escala.px(28)
            color: Colores.fondoTarjeta
            MouseArea { anchors.fill: parent }   // no dejar pasar el toque al fondo
            Column {
                id: columnaRol
                x: Escala.px(48); y: Escala.px(48)
                width: panelRol.width - Escala.px(96)
                spacing: Escala.px(16)
                Text {
                    width: parent.width
                    wrapMode: Text.WordWrap
                    horizontalAlignment: Text.AlignHCenter
                    text: raiz.filaSeleccionada === null ? ""
                          : I18n.t("usuarios_cuenta.elegir_rol", I18n.lang,
                                   { usuario: raiz.seleccionado,
                                     rol: raiz.etiquetaRol(raiz.filaSeleccionada.rol) })
                    color: Colores.textoPrimario
                    font.family: Tipografia.familia
                    font.weight: Tipografia.pesoSemiBold
                    font.pixelSize: Escala.fuente(30)
                }
                Repeater {
                    model: raiz.rolesDestino
                    delegate: Boton {
                        required property string modelData
                        objectName: "opcionRol_" + modelData
                        width: columnaRol.width
                        texto: raiz.etiquetaRol(modelData)
                        onPulsado: {
                            raiz._rolNuevo = modelData
                            elegirRol.visible = false
                            confirmarRol.abrir()
                        }
                    }
                }
                Boton {
                    objectName: "cancelarElegirRol"
                    width: columnaRol.width
                    secundario: true
                    texto: I18n.t("acciones.cancelar", I18n.lang)
                    onPulsado: elegirRol.visible = false
                }
            }
        }
    }
    DialogoConfirmacion {
        id: confirmarRol
        objectName: "confirmarCambiarRol"
        mensaje: raiz.filaSeleccionada === null || raiz._rolNuevo === "" ? ""
                 : I18n.t("usuarios_cuenta.confirmar_rol", I18n.lang,
                          { usuario: raiz.seleccionado,
                            anterior: raiz.etiquetaRol(raiz.filaSeleccionada.rol),
                            nuevo: raiz.etiquetaRol(raiz._rolNuevo) })
        textoConfirmar: I18n.t("usuarios_cuenta.cambiar_rol", I18n.lang)
        textoCancelar: I18n.t("acciones.cancelar", I18n.lang)
        onConfirmado: {
            cerrar()
            if (raiz._rolNuevo !== "")
                control.cambiarRol(raiz.seleccionado, raiz._rolNuevo)
            raiz._rolNuevo = ""
        }
        onDescartado: raiz._rolNuevo = ""
    }
    DialogoConfirmacion {
        id: confirmarEliminar
        objectName: "confirmarEliminarUsuario"
        mensaje: I18n.t("usuarios_cuenta.confirmar_eliminar", I18n.lang, { usuario: raiz.seleccionado })
        textoConfirmar: I18n.t("usuarios_cuenta.eliminar", I18n.lang)
        textoCancelar: I18n.t("acciones.cancelar", I18n.lang)
        colorConfirmar: Colores.peligroTexto
        onConfirmado: {
            cerrar()
            if (raiz.filaSeleccionada)
                control.eliminar(raiz.seleccionado)
        }
    }
}
