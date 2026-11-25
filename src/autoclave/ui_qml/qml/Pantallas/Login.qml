import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Effects
import QtQuick.Layouts
import Tema
import Autoclave.Controllers
import "../Componentes"
import Autoclave.I18n

// Pantalla 03 · Inicio de sesión.
// PENDIENTE (bloqueante real): el JSON de textos no trae "LOGIN" ni
// "Inicie sesión para continuar" — solo etiquetas de campo. Quedan como
// placeholder marcados abajo; hay que pedírselos al diseñador junto con
// el resto de textos que faltan.
// "INICIAR SESIÓN" se autentica contra el backend (POST /auth/login, T-8 de
// planeacion_backend_autenticacion.md) con LoginController, fuera del hilo de
// la GUI: mientras espera, el botón queda deshabilitado y se muestra
// "Validando…". Con sesión válida emite sesionIniciada (Main.qml abre
// OPCIONES) o, si la contraseña debe cambiarse, cambioClaveRequerido. Los
// mensajes salen de es.json por clave (sección "sesion"); con el usuario
// bloqueado, cuenta regresiva en m:ss y el botón (solo para ese usuario) se
// habilita al llegar a cero.
// La contraseña se vacía tras cada intento. Las etiquetas fijas de esta
// pantalla quedan para el plan de idiomas (planeacion_opciones.md §11).
// Los campos se escriben con el teclado en pantalla (PanelTeclado, inyectado
// por Main.qml como `teclado`): tocar un campo abre el alfanumérico, el campo
// muestra lo que se escribe, Confirmar guarda y pasa al siguiente campo (en
// el último, cierra). La contraseña va oculta también en el encabezado.
// D9-12 (H9, tanda 9): "Recordar usuario" recuerda solo el NOMBRE (nunca la
// contraseña) vía LoginController (archivo local, se escribe al entrar con
// éxito); al abrir, el campo usuario llega con el nombre recordado y la
// casilla marcada. "¿Olvidó su contraseña?" muestra/oculta la ayuda: el
// restablecimiento lo hace un administrador o ingeniero en OPCIONES › Usuarios
// (no hay recuperación por correo ni otro canal).
Item {
    id: raiz

    property QtObject teclado: null
    // T8 (§7.6): sin base de datos no se puede validar el login
    property QtObject puente: null
    readonly property bool sinBaseDatos: puente?.sinBaseDatos ?? false
    // TEC-D10: nombre de hasta 30 caracteres (USUARIO_MAX); la contraseña, hasta
    // 64 (PASSWORD_MAX de validacion_usuario.py, el mismo tope de CAMBIAR
    // CONTRASEÑA y Nuevo usuario), o no se podría entrar con una clave larga
    readonly property int longitudMaxima: 30
    readonly property int longitudMaximaClave: 64
    // Valores confirmados de los campos
    property string usuario: ""
    property string clave: ""
    // campo que se está escribiendo ("", "usuario" o "clave"): se resalta y
    // muestra lo que se lleva escrito; al cancelar vuelve a su valor
    property string campoActivo: ""
    Connections {
        target: raiz.teclado
        function onAbiertoChanged() { if (!raiz.teclado.abierto) raiz.campoActivo = "" }
        // Confirmar en el último campo inicia la sesión
        function onTerminado() { if (raiz.campoActivo !== "") raiz.iniciarSesion() }
    }
    // Orden de los campos: Confirmar en uno pasa al siguiente (PanelTeclado)
    readonly property var campos: [
        { nombre: "usuario", clave: "nombre_usuario", ocultar: false, maximo: longitudMaxima },
        { nombre: "clave",   clave: "contrasena",     ocultar: true,  maximo: longitudMaximaClave }
    ]
    function editar(nombre) {
        if (!teclado)
            return
        const i = campos.findIndex(c => c.nombre === nombre)
        const campo = campos[i]
        const siguiente = i + 1 < campos.length ? campos[i + 1].nombre : ""
        teclado.abrirAlfanumerico(I18n.t("formulario." + campo.clave, I18n.lang), raiz[nombre], campo.maximo,
                                  campo.ocultar, texto => raiz[nombre] = texto,
                                  siguiente ? () => raiz.editar(siguiente) : null)
        campoActivo = nombre
    }
    function textoCampo(nombre) {
        return campoActivo === nombre && teclado ? teclado.textoEnEdicion : raiz[nombre]
    }

    // Casa de la barra inferior: volver a la pantalla principal (la resuelve Main.qml)
    signal inicioPulsado()
    signal atrasPulsado()       // U2: pantalla anterior
    // Sesión validada (usuario, rol): Main.qml abre OPCIONES.
    signal sesionIniciada(string usuario, string rol)
    // Sesión válida con cambio de contraseña obligatorio: Main.qml abre CAMBIAR CONTRASEÑA
    signal cambioClaveRequerido()

    LoginController {
        id: sesion
        objectName: "loginController"
        onSesionIniciada: (usuario, rol) => raiz.sesionIniciada(usuario, rol)
        onCambioClaveRequerido: raiz.cambioClaveRequerido()
    }
    Component.onCompleted: usuario = sesion.usuarioRecordado
    property bool ayudaOlvidoVisible: false
    // el bloqueo es por usuario (como en el backend): otro usuario puede intentar
    readonly property bool puedeIntentar: !sesion.ocupado
        && !(sesion.bloqueado && usuario.trim().toLowerCase() === sesion.usuarioBloqueado)
    function iniciarSesion() {
        if (!puedeIntentar)
            return
        if (teclado)
            teclado.cerrar()   // lo escrito ya llegó al campo mientras se tecleaba
        sesion.iniciarSesion(usuario, clave)
        clave = ""
    }

    // Tanda horizontal: en el lienzo 1920x1200 (Escala.horizontal) la barra
    // flotante usa la escala del lienzo vertical (mismos px de diseño) y la
    // tarjeta pone el avatar a la izquierda y el formulario a la derecha,
    // arriba, para que los campos queden sobre el teclado en pantalla.
    readonly property bool hz: Escala.horizontal
    // tanda responsive: en vertical tampoco pasa la escala del ancho de diseño
    readonly property real escalaBarra: hz ? Escala.px(Escala.anchoVertical) / 1196 : Math.min(raiz.width, Escala.px(Escala.anchoVertical)) / 1196

    // Iconos del formulario: variante color/ (gris / azul del checkbox),
    // que es la que coincide con 05_PNG_REFERENCIA/pantalla_03_login.
    readonly property string iconos: "../../assets/iconos/color/"

    FondoApp { anchors.fill: parent }

    Column {
        anchors.fill: parent
        BarraSuperior {}   // transparente

        TarjetaContenido {
            id: tarjetaContenido
            objectName: "tarjetaLogin"
            width: parent.width - Escala.px(48)   // 24 a cada lado
            height: raiz.height - Escala.px(176) - raiz.escalaBarra * 201  // deja la barra flotante debajo
            anchors.horizontalCenter: parent.horizontalCenter

            contenido: [
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: Escala.px(24)   // relleno_tarjeta
                    spacing: 0

                    // horizontal: 40 (con la ayuda y el aviso sin base de datos abiertos el
                    // formulario no cabe en el alto de la tarjeta con 60 y 28 entre filas)
                    Item { Layout.preferredHeight: raiz.hz ? Escala.px(40) : Escala.px(60) }  // margen fijo antes del título

                    // Vertical: encabezado y, 60 más abajo, el formulario (una columna).
                    // Horizontal: encabezado en la mitad izquierda, formulario a la derecha.
                    GridLayout {
                        id: grilla
                        Layout.fillWidth: true
                        columns: raiz.hz ? 2 : 1
                        rowSpacing: Escala.px(60)
                        columnSpacing: 0

                    Column {
                        Layout.fillWidth: !raiz.hz
                        Layout.preferredWidth: raiz.hz ? grilla.width / 2 : -1
                        Layout.alignment: raiz.hz ? Qt.AlignTop : 0
                        spacing: Escala.px(28)

                        Text {
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: I18n.t("sesion.titulo_login", I18n.lang)
                            color: Colores.textoPrimario
                            font.family: Tipografia.familia
                            font.pixelSize: Escala.fuente(Tipografia.tituloPantallaTam)
                            font.weight: Tipografia.pesoBold
                        }

                        // Avatar placeholder — reemplazar por foto de usuario cuando exista
                        Rectangle {
                            anchors.horizontalCenter: parent.horizontalCenter
                            width: Escala.px(336); height: Escala.px(336); radius: width / 2
                            color: Colores.avatarFondo

                            IconoColor {
                                anchors.centerIn: parent
                                width: parent.width * 0.5
                                height: width
                                source: "../../assets/iconos/color/usuario.svg"
                                color: Colores.textoGuia
                            }
                        }

                        Text {
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: I18n.t("sesion.subtitulo_login", I18n.lang)
                            color: Colores.textoSecundario
                            font.family: Tipografia.familia
                            font.pixelSize: Escala.fuente(Tipografia.campoValorTam)
                        }
                    }

                    // Formulario angosto y centrado (756 de diseño, como la referencia).
                    // En un Layout el ancho se fija con preferredWidth: "width" lo pisa el layout.
                    Column {
                        Layout.preferredWidth: Escala.px(756)
                        Layout.alignment: raiz.hz ? Qt.AlignLeft | Qt.AlignTop : Qt.AlignHCenter
                        Layout.leftMargin: raiz.hz ? (grilla.width / 2 - Escala.px(756)) / 2 : 0
                        spacing: raiz.hz ? Escala.px(20) : Escala.px(28)

                        Rectangle {
                            width: parent.width; height: Escala.px(88); radius: Escala.px(6)
                            color: Colores.fondoCampo
                            border.color: raiz.campoActivo === "usuario" ? Colores.accionPrimario
                                                                         : Colores.bordeCampo
                            border.width: raiz.campoActivo === "usuario" ? 2 : 1

                            IconoColor {
                                id: iconoUsuario
                                anchors.left: parent.left
                                anchors.leftMargin: Escala.px(16)
                                anchors.verticalCenter: parent.verticalCenter
                                width: Escala.px(24); height: Escala.px(24)
                                source: raiz.iconos + "usuario.svg"
                                color: Colores.textoGuia
                            }

                            TextField {
                                id: campoUsuario
                                objectName: "campoUsuario"
                                Accessible.role: Accessible.EditableText
                                Accessible.name: I18n.t("formulario.nombre_usuario", I18n.lang)
                                readOnly: true   // se escribe con el teclado en pantalla
                                text: raiz.textoCampo("usuario")
                                // colores fijos: con Windows en modo oscuro, el estilo Basic
                                // toma la paleta del sistema y pinta el texto en blanco
                                color: Colores.textoPrimario
                                placeholderTextColor: Colores.textoGuia
                                font.family: Tipografia.familia
                                anchors.left: iconoUsuario.right
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.bottom: parent.bottom
                                anchors.leftMargin: Escala.px(16)
                                anchors.margins: Escala.px(4)
                                placeholderText: I18n.t("formulario.nombre_usuario", I18n.lang)
                                font.pixelSize: Escala.fuente(Tipografia.campoValorTam)
                                background: null
                            }
                            MouseArea {
                                Accessible.role: Accessible.EditableText
                                Accessible.name: I18n.t("formulario.nombre_usuario", I18n.lang)
                                anchors.fill: parent
                                anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height))   // tanda responsive: zona táctil mínima
                                onClicked: raiz.editar("usuario")
                            }
                        }

                        Rectangle {
                            width: parent.width; height: Escala.px(88); radius: Escala.px(6)
                            color: Colores.fondoCampo
                            border.color: raiz.campoActivo === "clave" ? Colores.accionPrimario
                                                                       : Colores.bordeCampo
                            border.width: raiz.campoActivo === "clave" ? 2 : 1

                            IconoColor {
                                id: iconoCandado
                                anchors.left: parent.left
                                anchors.leftMargin: Escala.px(16)
                                anchors.verticalCenter: parent.verticalCenter
                                width: Escala.px(24); height: Escala.px(24)
                                source: raiz.iconos + "candado.svg"
                                color: Colores.iconoCampo
                            }

                            // Alterna ver/ocultar la contraseña. Muestra "ojo_mostrar"
                            // mientras está oculta (la acción disponible es mostrarla).
                            IconoColor {
                                id: iconoOjo
                                anchors.right: parent.right
                                anchors.rightMargin: Escala.px(16)
                                anchors.verticalCenter: parent.verticalCenter
                                width: Escala.px(24); height: Escala.px(24)
                                source: raiz.iconos + (campoClave.echoMode === TextInput.Password
                                                       ? "ojo_mostrar.svg" : "ojo_ocultar.svg")
                                color: Colores.textoSecundario

                                MouseArea {
                                    Accessible.role: Accessible.Button
                                    Accessible.name: campoClave.echoMode === TextInput.Password ? I18n.t("accesible.login_mostrar_clave", I18n.lang) : I18n.t("accesible.login_ocultar_clave", I18n.lang)
                                    anchors.fill: parent
                                    anchors.margins: -(Escala.px(16) + Escala.margenTactil(Math.min(parent.width, parent.height) + 2 * Escala.px(16)))   // área táctil más grande que el icono
                                    onClicked: campoClave.echoMode =
                                        campoClave.echoMode === TextInput.Password
                                            ? TextInput.Normal : TextInput.Password
                                }
                            }

                            TextField {
                                id: campoClave
                                objectName: "campoClave"
                                Accessible.role: Accessible.EditableText
                                Accessible.name: I18n.t("formulario.contrasena", I18n.lang)
                                readOnly: true   // se escribe con el teclado en pantalla
                                text: raiz.textoCampo("clave")
                                color: Colores.textoPrimario
                                placeholderTextColor: Colores.textoGuia
                                font.family: Tipografia.familia
                                anchors.left: iconoCandado.right
                                anchors.right: iconoOjo.left
                                anchors.top: parent.top
                                anchors.bottom: parent.bottom
                                anchors.leftMargin: Escala.px(16)
                                anchors.rightMargin: Escala.px(16)
                                anchors.margins: Escala.px(4)
                                placeholderText: I18n.t("formulario.contrasena", I18n.lang)
                                echoMode: TextInput.Password
                                font.pixelSize: Escala.fuente(Tipografia.campoValorTam)
                                background: null
                            }
                            // todo el campo menos el ojo, que tiene su propio toque
                            MouseArea {
                                Accessible.role: Accessible.EditableText
                                Accessible.name: I18n.t("formulario.contrasena", I18n.lang)
                                anchors.left: parent.left
                                anchors.right: iconoOjo.left
                                anchors.rightMargin: Escala.px(16)   // no tapa el área ampliada del ojo
                                anchors.top: parent.top
                                anchors.bottom: parent.bottom
                                onClicked: raiz.editar("clave")
                            }
                        }

                        // PENDIENTE: el diseñador no entregó ícono de casilla vacía;
                        // desmarcada se ve solo el Rectangle con borde.
                        Row {
                            id: recordarUsuario
                            objectName: "casillaRecordarUsuario"
                            Accessible.role: Accessible.CheckBox
                            Accessible.name: I18n.t("formulario.recordar_usuario", I18n.lang)
                            Accessible.checkable: true
                            Accessible.checked: recordarUsuario.marcado
                            // Más angosto que los campos (625 vs 756), centrado.
                            // Dentro de un Column (no Layout): width + anchors.
                            width: Escala.px(625)
                            anchors.horizontalCenter: parent.horizontalCenter
                            readonly property bool marcado: sesion.recordarUsuario
                            spacing: Escala.px(16)

                            Rectangle {
                                anchors.verticalCenter: parent.verticalCenter
                                width: Escala.px(24); height: Escala.px(24)
                                radius: Escala.px(4)
                                color: Colores.fondoCampo
                                border.color: Colores.bordeCampo; border.width: 1

                                Image {
                                    anchors.fill: parent
                                    visible: recordarUsuario.marcado
                                    source: raiz.iconos + "casilla_marcada.svg"
                                    sourceSize.width: width
                                    sourceSize.height: height
                                }
                            }

                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                text: I18n.t("formulario.recordar_usuario", I18n.lang)
                                color: Colores.textoPrimario
                                font.family: Tipografia.familia
                                font.pixelSize: Escala.fuente(Tipografia.campoEtiquetaTam)
                                font.weight: Tipografia.pesoMedium
                            }

                            TapHandler { margin: Escala.margenTactil(Math.min(parent.width, parent.height)); onTapped: sesion.fijarRecordarUsuario(!recordarUsuario.marcado) }
                        }

                        Rectangle {
                            objectName: "botonIniciarSesion"
                            width: Escala.px(625); height: Escala.px(88); radius: Escala.px(6)
                            anchors.horizontalCenter: parent.horizontalCenter
                            color: Colores.accionPrimario
                            opacity: raiz.puedeIntentar ? 1 : 0.5

                            Row {
                                anchors.centerIn: parent
                                spacing: Escala.px(16)

                                // No hay variante blanca del ícono: se aclara el
                                // mono/ (casi negro) a blanco con brillo máximo.
                                Image {
                                    id: iconoBoton
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: Escala.px(32); height: Escala.px(32)
                                    source: "../../assets/iconos/mono/usuario.svg"
                                    sourceSize.width: width
                                    sourceSize.height: height
                                    visible: false
                                }
                                MultiEffect {
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: iconoBoton.width; height: iconoBoton.height
                                    source: iconoBoton
                                    brightness: 1.0
                                }

                                Text {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: I18n.t("acciones.iniciar_sesion", I18n.lang)
                                    color: Colores.textoSobreAccion
                                    font.family: Tipografia.familia
                                    font.pixelSize: Escala.fuente(Tipografia.botonEtiquetaTam)
                                    font.weight: Tipografia.pesoSemiBold
                                }
                            }
                            MouseArea {
                                Accessible.role: Accessible.Button
                                Accessible.name: I18n.t("acciones.iniciar_sesion", I18n.lang)
                                anchors.fill: parent
                                anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height))   // tanda responsive: zona táctil mínima
                                enabled: raiz.puedeIntentar
                                onClicked: raiz.iniciarSesion()
                            }
                        }

                        // "Validando…" mientras espera; si no, el mensaje de la última respuesta
                        Text {
                            objectName: "mensajeLogin"
                            anchors.horizontalCenter: parent.horizontalCenter
                            width: parent.width
                            horizontalAlignment: Text.AlignHCenter
                            wrapMode: Text.WordWrap
                            visible: text !== ""
                            text: sesion.ocupado ? I18n.t("sesion.validando", I18n.lang)
                                : sesion.mensajeClave !== ""
                                    ? I18n.t(sesion.mensajeClave, I18n.lang, { tiempo: sesion.tiempoBloqueo })
                                    : ""
                            color: sesion.ocupado ? Colores.textoSecundario : Colores.peligroTexto
                            font.family: Tipografia.familia
                            font.pixelSize: Escala.fuente(Tipografia.campoEtiquetaTam)
                            font.weight: Tipografia.pesoMedium
                        }

                        Text {
                            objectName: "enlaceOlvidoClave"
                            Accessible.role: Accessible.Button
                            Accessible.name: I18n.t("formulario.olvido_contrasena", I18n.lang)
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: I18n.t("formulario.olvido_contrasena", I18n.lang)
                            color: Colores.accionPrimarioTexto
                            font.family: Tipografia.familia
                            font.pixelSize: Escala.fuente(22)
                            TapHandler { margin: Escala.margenTactil(Math.min(parent.width, parent.height)); onTapped: raiz.ayudaOlvidoVisible = !raiz.ayudaOlvidoVisible }
                        }
                        // PROVISIONAL (sin diseño): ayuda en línea bajo el enlace
                        Text {
                            objectName: "ayudaOlvidoClave"
                            visible: raiz.ayudaOlvidoVisible
                            anchors.horizontalCenter: parent.horizontalCenter
                            width: parent.width
                            horizontalAlignment: Text.AlignHCenter
                            wrapMode: Text.WordWrap
                            text: I18n.t("sesion.ayuda_olvido_clave", I18n.lang)
                            color: Colores.textoSecundario
                            font.family: Tipografia.familia
                            font.pixelSize: Escala.fuente(Tipografia.campoEtiquetaTam)
                        }

                        // T8 (§7.6), PROVISIONAL (sin diseño): sin base de datos el
                        // login no valida; los ciclos se inician sin operador desde el
                        // menú principal, con confirmación en cada ciclo
                        Text {
                            objectName: "avisoSinBaseDatos"
                            visible: raiz.sinBaseDatos
                            anchors.horizontalCenter: parent.horizontalCenter
                            width: parent.width
                            horizontalAlignment: Text.AlignHCenter
                            wrapMode: Text.WordWrap
                            text: I18n.t("sesion.sin_bd", I18n.lang)
                            color: Colores.peligroTexto
                            font.family: Tipografia.familia
                            font.pixelSize: Escala.fuente(Tipografia.campoEtiquetaTam)
                            font.weight: Tipografia.pesoMedium
                        }
                        Rectangle {
                            objectName: "botonSinOperador"
                            Accessible.role: Accessible.Button
                            Accessible.name: I18n.t("sesion.continuar_sin_operador", I18n.lang)
                            visible: raiz.sinBaseDatos
                            anchors.horizontalCenter: parent.horizontalCenter
                            width: textoSinOperador.implicitWidth + Escala.px(64)
                            height: Escala.px(72)
                            radius: Escala.px(36)
                            color: Colores.accionPrimarioTexto
                            Text {
                                id: textoSinOperador
                                anchors.centerIn: parent
                                text: I18n.t("sesion.continuar_sin_operador", I18n.lang)
                                color: Colores.textoSobreAccion
                                font.family: Tipografia.familia
                                font.weight: Tipografia.pesoSemiBold
                                font.pixelSize: Escala.fuente(22)
                            }
                            MouseArea { anchors.fill: parent; anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height)); onClicked: raiz.inicioPulsado() }
                        }
                    }
                    }

                    Item { Layout.fillHeight: true }   // espaciador elástico: el hueco queda abajo

                    Item { Layout.preferredHeight: Escala.px(24) }  // aire antes del divisor
                }
            ]
        }
    }

    // Barra inferior flotante, fuera de la tarjeta (misma colocación que Opciones.qml)
    BarraInferiorMenu {
        id: barraInferior
        objectName: "barraInferiorLogin"
        escala: raiz.escalaBarra
        // D8-5.2: mismo x y ancho que la tarjeta de contenido de encima
        x: tarjetaContenido.x
        width: tarjetaContenido.width
        y: raiz.height - 171 * escala
        inicioActivo: true
        onAtrasPulsado: raiz.atrasPulsado()
        onInicioPulsado: raiz.inicioPulsado()
    }
}
