pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Shapes
import Tema
import "../Componentes"
import Autoclave.I18n

// Menú Principal (planeacion_menu_principal_ui_qml.md, Fase 3). Referencia:
// docs/mockups/menu_principal_v3.png (1188 x 1906).
//
// Geometría: px del marco del diseñador (1196 x 1917, el de PantallaPreciclo.qml)
// escalados con m() (D-18). El v3 está desplazado respecto a ese marco: sus
// coordenadas pasan al marco restando 5 en x y 1 en y (medido sobre el
// encabezado y la barra inferior, que coinciden con los de PantallaPreciclo.qml;
// ver informe de Fase 3). Alto flexible (9:16): encabezado anclado arriba, barra
// inferior anclada abajo, y el alto sobrante se reparte en dos partes iguales:
// entre las tarjetas de menú y el resumen, y entre el resumen y la barra.
//
// Solo composición: los datos vienen de `resumen` (bridge/resumen_sistema.py,
// solo lectura) y del contador de alarmas de `puente` (UiBridge); las acciones
// solo emiten señales (la navegación real es la Fase 4, diferida).
Item {
    id: raiz

    // Los inyecta quien usa la pantalla (arnés de pruebas por ahora)
    property QtObject puente: null      // UiBridge: alarmas de la campana (contador y panel)
    property QtObject resumen: null     // ResumenSistema (o datos de ejemplo del arnés)
    property QtObject infoEquipo: null  // InfoEquipo: panel de información del equipo
    // ComandosSistema (E5): Apagar equipo en el panel de equipo
    property QtObject comandosSistema: null
    property QtObject historial: null   // CiclosHistorial: listados de Ciclos hoy e Historial
    property QtObject acciones: null    // AccionesCiclos: imprimir / enviar por correo (Historial)
    property QtObject teclado: null     // PanelTeclado: correo de destino escrito a mano
    // Casa de la barra: activa cuando hay una pantalla a la que regresar (la de
    // preciclo o la de ciclo en curso, desde cuyo engranaje se abrió el menú)
    property bool inicioActivo: false
    // REP-13 (DR-D10): sesión de la ventana (Main.qml, sesion_backend). Sin ella
    // los selectores de destino solo ofrecen los guardados; sin guardados,
    // Enviar queda deshabilitado con «No hay destinatarios guardados».
    property bool sesionActiva: false
    readonly property bool hayDestinoCorreo: sesionActiva || (acciones?.destinos ?? []).length > 0
    function textoEnviarCorreo(listo) {
        return !listo ? I18n.t("menu.correo_no_configurado", I18n.lang)
             : !hayDestinoCorreo ? I18n.t("reportes.destino_sin_guardados", I18n.lang)
             : I18n.t("menu.enviar_correo", I18n.lang)
    }

    // ---- acciones: las resuelve quien usa la pantalla (Main.qml) ----
    signal iniciarSesionPulsado()       // abre el login QML (Main.qml)
    signal campanaPulsada()
    signal atrasPulsado()       // U2: pantalla anterior (no cierra sesión)
    signal inicioPulsado()
    signal historialPulsado()
    signal reportesPulsado()
    signal informacionPulsado()
    signal ciclosTotalesPulsado()
    signal ciclosHoyPulsado()
    signal mantenimientoPulsado()
    signal ultimoCicloPulsado()


    readonly property string sinDato: "—"
    function dato(v) { return (v === undefined || v === null || v === "") ? sinDato : v }

    readonly property real anchoMockup: 1196
    readonly property real altoMockup: 1917
    // Tanda horizontal: en el lienzo horizontal la escala es la del lienzo
    // vertical (mismos px de diseño), no el ancho de la pantalla; las posiciones
    // horizontales (hz) van en dos columnas: tarjetas de menú a la izquierda y
    // Resumen del Sistema a la derecha (2 x 2), con la barra inferior a lo ancho.
    readonly property bool hz: Escala.horizontal
    // Tanda responsive: en vertical la escala no pasa la del ancho de diseño;
    // si el lienzo es más ancho que 5:8, las tarjetas y la barra se estiran a
    // lo ancho entre los márgenes de 54 (hx/hw; a 1200x1920 valen lo de siempre)
    readonly property real escala: hz ? Escala.px(Escala.anchoVertical) / anchoMockup : Math.min(width, Escala.px(Escala.anchoVertical)) / anchoMockup
    // ancho del marco en px del mockup (1196 en vertical; 1913,6 en horizontal)
    readonly property real anchoMarco: width / escala
    // columna derecha (solo horizontal): de 1158 al margen derecho de 54
    readonly property real _xDer: 1158
    readonly property real _anchoDer: anchoMarco - 54 - _xDer
    readonly property real _anchoResumenHz: (_anchoDer - 19) / 2
    function m(v) { return v * escala }
    readonly property real _dxV: hz ? 0 : (width - Math.min(width, Escala.px(Escala.anchoVertical))) / escala
    readonly property real _sx: hz ? 1 : (anchoMockup - 108 + _dxV) / (anchoMockup - 108)
    function hx(x) { return hz ? x : 54 + (x - 54) * _sx }
    function hw(w) { return hz ? w : w * _sx }
    function fuente(v) { return Math.max(1, Math.round(m(v))) }
    // Alto sobrante en px del mockup (0 en el marco de diseño) y su mitad
    readonly property real _extra: Math.max(0, height / escala - altoMockup)
    readonly property real _desfaseResumen: _extra / 2

    readonly property string iconosMono: "../../assets/iconos/mono/"
    readonly property string iconosColor: "../../assets/iconos/color/"

    // ---- datos (todo "—" si falta) ----
    readonly property bool sinConexion: resumen?.sinConexion ?? false
    // Resultado de un ciclo por su clave (COMPLETADO / CANCELADO / FALLO, o "")
    function textoDeResultado(clave) {
        return clave ? I18n.t("menu.resultado_" + clave.toLowerCase(), I18n.lang) : sinDato
    }
    // COMPLETADO verde (mockup); FALLO y CANCELADO PROVISIONALES: tonos de peligro y
    // advertencia, NO los colores de alarma reservados por IEC 60601-1-8
    function colorDeResultado(clave) {
        return clave === "COMPLETADO" ? Colores.menuVerdeTexto
             : clave === "FALLO" ? Colores.peligroTexto
             : clave === "CANCELADO" ? Colores.advertenciaTexto
             : Colores.textoPrimario
    }
    readonly property string claveResultado: resumen?.ultimoResultado ?? ""
    // P4 (tanda 16, D-14.4): un último ciclo NO CONFORME se rotula así (en el
    // detalle queda además su resultado técnico, COMPLETADO)
    readonly property bool ultimoNoConforme: resumen?.ultimoNoConforme ?? false
    readonly property string textoResultado: ultimoNoConforme
        ? I18n.t("menu.resultado_no_conforme", I18n.lang) : textoDeResultado(claveResultado)
    readonly property color colorResultado: ultimoNoConforme
        ? Colores.peligroTexto : colorDeResultado(claveResultado)

    // Abre una ventana flotante por nombre ("ultimo_ciclo", "mantenimiento",
    // "ciclos_hoy", "historial", "reportes"), como si se tocara su tarjeta (arnés y capturas)
    function abrirVentana(nombre) {
        if (nombre === "ultimo_ciclo") ventanaUltimoCiclo.abrir()
        else if (nombre === "mantenimiento") ventanaMantenimiento.abrir()
        else if (nombre === "ciclos_hoy") ventanaCiclosHoy.abrir()
        else if (nombre === "historial") ventanaHistorial.abrir()
        else if (nombre === "reportes") raiz.reportesPulsado()
    }

    // La pantalla activa consulta el resumen y lo sondea cada 10 s (§6.5)
    function _activar() { if (visible) resumen?.iniciar(); else resumen?.detener() }
    onVisibleChanged: _activar()
    onResumenChanged: _activar()
    Component.onCompleted: _activar()
    Component.onDestruction: resumen?.detener()

    // ======================= fondo y encabezado =======================
    FondoApp { anchors.fill: parent }

    EncabezadoMenu {
        objectName: "encabezadoMenu"
        escala: raiz.escala
        // alarmas más avisos de seguridad del panel (U1 de la tanda 2)
        conteoAlarmas: raiz.puente ? panelNotificaciones.conteoTotal : -1
        urgente: panelNotificaciones.urgente
        enCurso: panelNotificaciones.avisoEnCurso
        parpadeo: panelNotificaciones.parpadeo
        onCampanaPulsada: { raiz.campanaPulsada(); panelNotificaciones.abrir() }
    }

    // Aviso de backend sin respuesta (D-16). PROVISIONAL: sin diseño del diseñador.
    Rectangle {
        objectName: "avisoSinConexion"
        visible: raiz.sinConexion
        anchors.horizontalCenter: parent.horizontalCenter
        y: raiz.m(192)
        width: textoAviso.implicitWidth + raiz.m(64)
        height: raiz.m(56)
        radius: height / 2
        color: Colores.fondoTarjeta
        opacity: 0.92
        Text {
            id: textoAviso
            anchors.centerIn: parent
            text: I18n.t("menu.sin_conexion", I18n.lang)
            color: Colores.textoSecundario
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoSemiBold
            font.pixelSize: raiz.fuente(24)
        }
    }

    // ======================= título =======================
    // Casa de contorno dibujada (en assets solo hay casa rellena): caja 57 x 57 en (567, 262)
    Shape {
        // horizontal: a la izquierda del título, sobre la columna de tarjetas
        x: raiz.hz ? raiz.m(596.5) - tituloMenu.width / 2 - raiz.m(57 + 24) : raiz.m(raiz.hx(595.5) - 28.5)
        y: raiz.hz ? raiz.m(230) - raiz.m(57) + raiz.m(8) : raiz.m(262)
        width: raiz.m(57); height: raiz.m(57)
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: Colores.textoSobreAccion
            strokeWidth: raiz.m(3.3)
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            PathPolyline {
                path: [Qt.point(raiz.m(1.5), raiz.m(28)), Qt.point(raiz.m(28.5), raiz.m(1.5)),
                       Qt.point(raiz.m(55.5), raiz.m(28))]
            }
            PathPolyline {
                path: [Qt.point(raiz.m(9), raiz.m(20)), Qt.point(raiz.m(9), raiz.m(55.5)),
                       Qt.point(raiz.m(22), raiz.m(55.5)), Qt.point(raiz.m(22), raiz.m(37)),
                       Qt.point(raiz.m(35), raiz.m(37)), Qt.point(raiz.m(35), raiz.m(55.5)),
                       Qt.point(raiz.m(48), raiz.m(55.5)), Qt.point(raiz.m(48), raiz.m(20))]
            }
        }
    }

    component Titulo: Text {
        property real cx: 0
        property real bl: 0
        x: raiz.m(cx) - width / 2
        y: raiz.m(bl) - baselineOffset
        color: Colores.textoSobreAccion
        font.family: Tipografia.familia
        font.weight: Tipografia.pesoSemiBold
        font.pixelSize: raiz.fuente(39)
    }
    Titulo { id: tituloMenu; objectName: "tituloMenu"; cx: raiz.hx(596.5) + (raiz.hz ? (57 + 24) / 2 : 0); bl: raiz.hz ? 238 : 390; text: I18n.t("menu.titulo", I18n.lang) }

    // ======================= tarjetas de menú =======================
    component Fila1: TarjetaMenu {
        escala: raiz.escala
        y: raiz.m(raiz.hz ? 290 : 499); height: raiz.m(320)
    }
    component Fila2: TarjetaMenu {
        escala: raiz.escala
        y: raiz.m(raiz.hz ? 644 : 843); width: raiz.m(349); height: raiz.m(320)
        tamTitulo: 25; tamDescripcion: 21
    }

    Fila1 {
        objectName: "tarjetaIniciarSesion"
        x: raiz.m(54); width: raiz.m(raiz.hw(716))
        titulo: I18n.t("acciones.iniciar_sesion", I18n.lang)
        descripcion: I18n.t("menu.iniciar_sesion_desc", I18n.lang)
        icono: raiz.iconosMono + "usuario.svg"
        tamIcono: 87
        colorAcento: Colores.menuVerde
        colorTitulo: Colores.menuVerdeTexto
        aroAcento: true
        conBorde: true
        onPulsada: raiz.iniciarSesionPulsado()
    }
    // Historial: listado de ciclos con filtro diario / semanal / mensual, solo
    // para ver (decisión de Cristian Cubides, 2026-10-02)
    Fila1 {
        objectName: "tarjetaHistorial"
        x: raiz.m(raiz.hx(789)); width: raiz.m(raiz.hw(350))
        titulo: I18n.t("modulos.historial", I18n.lang)
        descripcion: I18n.t("menu.historial_desc", I18n.lang)
        // variante color: glifo morado con su propio aro gris, como el v3
        icono: raiz.iconosColor + "historial.svg"
        iconoTenido: false
        iconoIncluyeAro: true
        onPulsada: { raiz.historialPulsado(); ventanaHistorial.abrir() }
    }
    // Reportes: resumen por periodo (decisión de Cristian Cubides, 2026-10-06); el
    // consolidado y las alarmas se agregan después como pestañas
    // U5 (tanda 3): sin la tarjeta "Tiempo adicional de secado", Reportes e
    // Información ocupan la fila a mitad de ancho cada una (54..1139 con 19 de
    // separación, como entre Iniciar sesión e Historial)
    Fila2 {
        objectName: "tarjetaReportes"
        x: raiz.m(54); width: raiz.m(raiz.hw(533))
        titulo: I18n.t("modulos.reportes", I18n.lang)
        descripcion: I18n.t("menu.reportes_desc", I18n.lang)
        icono: raiz.iconosMono + "reportes.svg"
        tamIcono: 85
        colorAcento: Colores.menuNaranja
        onPulsada: raiz.reportesPulsado()
    }
    Fila2 {
        objectName: "tarjetaInformacion"
        x: raiz.m(raiz.hx(606)); width: raiz.m(raiz.hw(533))
        // Abre la información del equipo, el mismo panel que el recuadro de modelo
        // y serie de PantallaPreciclo.qml (decisión de Cristian Cubides, 2026-10-02)
        titulo: I18n.t("modulos.informacion", I18n.lang)
        descripcion: I18n.t("menu.informacion_desc", I18n.lang)
        icono: raiz.iconosMono + "informacion.svg"
        iconoIncluyeAro: true
        colorAcento: Colores.menuAzul
        aroAcento: true
        onPulsada: {
            raiz.informacionPulsado()
            raiz.infoEquipo?.actualizar()
            panelEquipo.abrir()
        }
    }

    // ======================= resumen del sistema =======================
    Item {
        id: bloqueResumen
        width: parent.width
        height: parent.height
        y: raiz.m(raiz._desfaseResumen)

        Titulo { objectName: "tituloResumen"; cx: raiz.hz ? raiz._xDer + raiz._anchoDer / 2 : raiz.hx(598); bl: raiz.hz ? 238 : 1244; text: I18n.t("menu.resumen", I18n.lang) }

        // horizontal: 2 x 2 en la columna derecha (fila 0 arriba, 1 abajo)
        component Resumen: TarjetaResumen {
            property int filaHz: 0
            property int colHz: 0
            escala: raiz.escala
            y: raiz.m(raiz.hz ? 290 + filaHz * 344 : 1295); height: raiz.m(330)
        }
        function xHz(col) { return raiz.m(raiz._xDer + col * (raiz._anchoResumenHz + 19)) }

        // Solo informativa: se ve normal pero no es botón (decisión de Cristian Cubides, 2026-10-02)
        Resumen {
            objectName: "resumenCiclosTotales"
            x: raiz.hz ? bloqueResumen.xHz(0) : raiz.m(54); width: raiz.m(raiz.hz ? raiz._anchoResumenHz : raiz.hw(230))
            interactiva: false
            icono: raiz.iconosMono + "ciclos_totales.svg"
            tamIcono: 79
            colorAcento: Colores.menuAzul
            rotulo: I18n.t("menu.ciclos_totales", I18n.lang)
            valor: raiz.dato(raiz.resumen?.ciclosTotales)   // TODO(MP-06a): último numero_ciclo
            subrotulo: I18n.t("menu.realizados", I18n.lang)
            onPulsada: raiz.ciclosTotalesPulsado()
        }
        Resumen {
            objectName: "resumenMantenimiento"
            colHz: 1
            x: raiz.hz ? bloqueResumen.xHz(1) : raiz.m(raiz.hx(300)); width: raiz.m(raiz.hz ? raiz._anchoResumenHz : raiz.hw(293))
            icono: raiz.iconosMono + "mantenimiento.svg"
            tamIcono: 73
            colorAcento: Colores.menuNaranja
            rotulo: I18n.t("menu.proximo_mantenimiento", I18n.lang)
            // M1 (tanda 3): fecha del próximo mantenimiento; "VENCIDO" si ya pasó
            valor: (raiz.resumen?.mantenimientoVencido ?? false)
                   ? I18n.t("menu.vencido", I18n.lang)
                   : raiz.dato(raiz.resumen?.proximoMantenimiento)
            onPulsada: { raiz.mantenimientoPulsado(); ventanaMantenimiento.abrir() }
        }
        // Abre el listado de los ciclos terminados hoy; tocar uno muestra su gráfica y datos
        Resumen {
            objectName: "resumenCiclosHoy"
            filaHz: 1
            x: raiz.hz ? bloqueResumen.xHz(0) : raiz.m(raiz.hx(609)); width: raiz.m(raiz.hz ? raiz._anchoResumenHz : raiz.hw(206))
            icono: raiz.iconosMono + "reloj.svg"
            iconoIncluyeAro: true
            colorAcento: Colores.menuMorado
            rotulo: I18n.t("menu.ciclos_hoy", I18n.lang)
            valor: raiz.dato(raiz.resumen?.ciclosHoy)
            subrotulo: I18n.t("menu.realizados", I18n.lang)
            onPulsada: { raiz.ciclosHoyPulsado(); ventanaCiclosHoy.abrir() }
        }
        Resumen {
            objectName: "resumenUltimoCiclo"
            filaHz: 1; colHz: 1
            x: raiz.hz ? bloqueResumen.xHz(1) : raiz.m(raiz.hx(831)); width: raiz.m(raiz.hz ? raiz._anchoResumenHz : raiz.hw(308))
            icono: raiz.iconosMono + "reproducir.svg"
            iconoIncluyeAro: true
            colorAcento: Colores.menuAzul
            rotulo: I18n.t("menu.ultimo_ciclo", I18n.lang)
            onPulsada: { raiz.ultimoCicloPulsado(); ventanaUltimoCiclo.abrir() }
            DetalleUltimoCiclo {
                escala: raiz.escala
                fecha: raiz.dato(raiz.resumen?.ultimoFecha)
                hora: raiz.dato(raiz.resumen?.ultimoHora)
                rotuloPrograma: I18n.t("menu.programa", I18n.lang)
                programa: raiz.dato(raiz.resumen?.ultimoPrograma)
                rotuloResultado: I18n.t("menu.resultado", I18n.lang)
                resultado: raiz.textoResultado
                colorResultado: raiz.colorResultado
            }
        }
    }

    // ======================= barra inferior (anclada abajo) =======================
    BarraInferiorMenu {
        objectName: "barraInferiorMenu"
        // D8-5.2: el Menú no tiene una tarjeta única; la barra mide lo mismo
        // que la grilla de tarjetas de encima (x 54 a 1139 del lienzo)
        x: raiz.m(54)
        width: raiz.m(raiz.hz ? raiz.anchoMarco - 54 - 54 : raiz.hw(1139 - 54))
        y: parent.height - raiz.m(raiz.altoMockup - 1746)
        escala: raiz.escala
        inicioActivo: raiz.inicioActivo
        onAtrasPulsado: raiz.atrasPulsado()
        onInicioPulsado: raiz.inicioPulsado()
    }

    // ======================= ventanas flotantes (D-21, PROVISIONALES) =======================
    component Campo: Column {
        property string rotulo: ""
        property string valor: ""
        property string detalle: ""     // texto pequeño bajo el valor (opcional)
        property color colorValor: Colores.textoPrimario
        spacing: raiz.m(6)
        Text {
            text: parent.rotulo
            color: Colores.textoSecundario
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoMedium
            font.pixelSize: raiz.fuente(22)
        }
        Text {
            width: parent.width
            wrapMode: Text.Wrap
            text: parent.valor
            color: parent.colorValor
            font.family: Tipografia.familia
            font.weight: Tipografia.pesoBold
            font.pixelSize: raiz.fuente(28)
        }
        Text {
            visible: text !== ""
            width: parent.width
            wrapMode: Text.Wrap
            text: parent.detalle
            color: Colores.textoSecundario
            font.family: Tipografia.familia
            font.pixelSize: raiz.fuente(18)
        }
    }

    VentanaFlotante {
        id: ventanaUltimoCiclo
        objectName: "ventanaUltimoCiclo"
        escala: raiz.escala
        altoTarjeta: 1500
        titulo: I18n.t("menu.ventana_ultimo_ciclo", I18n.lang)
        // la curva se pide solo al abrir (GET /cycle/history/{id}/graph)
        onMostrada: raiz.resumen?.cargarGraficaUltimo()

        DetalleCiclo {
            objectName: "detalleUltimoCiclo"
            anchors.fill: parent
            escala: raiz.escala
            fecha: raiz.dato(raiz.resumen?.ultimoFecha)
            hora: raiz.dato(raiz.resumen?.ultimoHora)
            programa: raiz.dato(raiz.resumen?.ultimoPrograma)
            programaNombre: raiz.dato(raiz.resumen?.ultimoProgramaNombre)
            resultadoTexto: raiz.textoDeResultado(raiz.claveResultado)
            resultadoDetalle: raiz.resumen?.ultimoResultadoDetalle ?? ""
            colorResultado: raiz.colorDeResultado(raiz.claveResultado)
            noConforme: raiz.ultimoNoConforme
            operador: raiz.dato(raiz.resumen?.ultimoOperador)
            datosGrafica: raiz.resumen?.datosGraficaUltimo ?? ({ t_min: [], temp_camara: [], temp_ref: [], pres_camara: [] })
            fasesGrafica: raiz.resumen?.fasesGraficaUltimo ?? []
            terminacionGrafica: raiz.resumen?.terminacionGraficaUltimo ?? ({})
            graficaDisponible: raiz.resumen?.graficaUltimoDisponible ?? false
            capaPantallaCompleta: raiz
        }
    }

    // M1 (tanda 3): vencimiento, último mantenimiento y ciclos restantes
    VentanaFlotante {
        id: ventanaMantenimiento
        objectName: "ventanaMantenimiento"
        escala: raiz.escala
        altoTarjeta: 520
        // horizontal: tres datos cortos; la tarjeta conserva el ancho vertical
        anchoRecuadroHz: 1128
        titulo: I18n.t("menu.ventana_mantenimiento", I18n.lang)
        Column {
            width: parent.width
            spacing: raiz.m(28)
            Campo {
                width: parent.width
                objectName: "campoProximoMantenimiento"
                rotulo: I18n.t("menu.proximo_vencimiento", I18n.lang)
                valor: (raiz.resumen?.mantenimientoVencido ?? false)
                       ? I18n.t("menu.vencido", I18n.lang)
                       : raiz.dato(raiz.resumen?.proximoMantenimiento)
            }
            Campo { width: parent.width; rotulo: I18n.t("menu.ultimo_mantenimiento", I18n.lang); valor: raiz.dato(raiz.resumen?.ultimoMantenimiento) }
            Campo { width: parent.width; rotulo: I18n.t("menu.ciclos_restantes", I18n.lang); valor: raiz.dato(raiz.resumen?.ciclosRestantesMantenimiento) }
        }
    }

    // Mensaje centrado de un listado: cargando, sin conexión o sin ciclos
    component AvisoLista: Text {
        anchors.centerIn: parent
        width: parent.width
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.WordWrap
        color: Colores.textoSecundario
        font.family: Tipografia.familia
        font.weight: Tipografia.pesoSemiBold
        font.pixelSize: raiz.fuente(26)
        text: (raiz.historial?.cargando ?? false) && (raiz.historial?.ciclos?.length ?? 0) === 0
              ? I18n.t("menu.cargando", I18n.lang)
              : (raiz.historial?.sinConexion ?? false) ? I18n.t("menu.sin_conexion", I18n.lang)
              : (raiz.historial?.ciclos?.length ?? 0) === 0 ? I18n.t("menu.sin_ciclos", I18n.lang)
              : ""
        visible: text !== ""
    }
    component NotaTruncado: Text {
        visible: raiz.historial?.truncado ?? false
        text: I18n.t("menu.lista_truncada", I18n.lang)
        color: Colores.textoSecundario
        font.family: Tipografia.familia
        font.pixelSize: raiz.fuente(20)
    }

    // Ciclos hoy: listado de los ciclos terminados desde las 00:00 (los mismos que
    // cuenta la tarjeta); tocar uno muestra su gráfica y sus datos en la misma
    // ventana, con un botón para volver al listado.
    VentanaFlotante {
        id: ventanaCiclosHoy
        objectName: "ventanaCiclosHoy"
        escala: raiz.escala
        altoTarjeta: 1500
        // fila elegida del listado (null = se muestra el listado)
        property var seleccion: null
        titulo: seleccion ? I18n.t("menu.ciclo_titulo", I18n.lang) + " " + seleccion.numero
                          : I18n.t("menu.ventana_ciclos_hoy", I18n.lang)
        onMostrada: { seleccion = null; raiz.historial?.consultar("dia", true) }
        onCerrada: { seleccion = null; raiz.historial?.limpiarGrafica() }

        Item {
            anchors.fill: parent
            visible: ventanaCiclosHoy.seleccion === null
            ListaCiclos {
                objectName: "listaCiclosHoy"
                anchors.fill: parent
                anchors.bottomMargin: notaHoy.visible ? notaHoy.height + raiz.m(12) : 0
                escala: raiz.escala
                ciclos: raiz.historial?.ciclos ?? []
                seleccionable: true
                textoResultado: raiz.textoDeResultado
                colorResultado: raiz.colorDeResultado
                onCicloElegido: (fila) => {
                    ventanaCiclosHoy.seleccion = fila
                    raiz.historial?.cargarGrafica(fila.id, fila.resultado_detalle || fila.resultado || "")
                }
                AvisoLista { anchors.verticalCenterOffset: raiz.m(28) }
            }
            NotaTruncado { id: notaHoy; anchors.bottom: parent.bottom }
        }

        Item {
            anchors.fill: parent
            visible: ventanaCiclosHoy.seleccion !== null
            // Volver al listado
            Item {
                id: volver
                objectName: "botonVolverListado"
                width: textoVolver.implicitWidth + raiz.m(56); height: raiz.m(56)
                Rectangle {
                    anchors.fill: parent
                    radius: height / 2
                    color: Colores.fondoSutil
                    border.width: raiz.m(2); border.color: Colores.bordeDivisor
                }
                Text {
                    id: textoVolver
                    anchors.centerIn: parent
                    text: "\u2039  " + I18n.t("menu.volver", I18n.lang)
                    color: Colores.textoPrimario
                    font.family: Tipografia.familia
                    font.weight: Tipografia.pesoSemiBold
                    font.pixelSize: raiz.fuente(22)
                }
                MouseArea {
                    Accessible.role: Accessible.Button
                    Accessible.name: I18n.t("menu.volver", I18n.lang)
                    anchors.fill: parent
                    anchors.margins: -Escala.margenTactil(Math.min(parent.width, parent.height))   // tanda responsive: zona táctil mínima
                    onClicked: { ventanaCiclosHoy.seleccion = null; raiz.historial?.limpiarGrafica() }
                }
            }
            // horizontal: Volver arriba de la columna de datos y la gráfica a todo el alto
            DetalleCiclo {
                objectName: "detalleCicloHoy"
                anchors.top: raiz.hz ? parent.top : volver.bottom
                anchors.topMargin: raiz.hz ? 0 : raiz.m(24)
                reservaSuperiorHz: raiz.hz ? volver.height + raiz.m(24) : 0
                anchors.bottom: parent.bottom
                width: parent.width
                escala: raiz.escala
                readonly property var c: ventanaCiclosHoy.seleccion ?? ({})
                fecha: raiz.dato(c.fecha)
                hora: raiz.dato(c.hora)
                programa: raiz.dato(c.programa)
                programaNombre: raiz.dato(c.programa_nombre)
                resultadoTexto: raiz.textoDeResultado(c.resultado ?? "")
                resultadoDetalle: c.resultado_detalle ?? ""
                colorResultado: raiz.colorDeResultado(c.resultado ?? "")
                noConforme: c.no_conforme === true   // P4 (D-14.4)
                operador: raiz.dato(c.operador)
                datosGrafica: raiz.historial?.datosGrafica ?? ({ t_min: [], temp_camara: [], temp_ref: [], pres_camara: [] })
                fasesGrafica: raiz.historial?.fasesGrafica ?? []
                terminacionGrafica: raiz.historial?.terminacionGrafica ?? ({})
                graficaDisponible: raiz.historial?.graficaDisponible ?? false
                capaPantallaCompleta: raiz
            }
        }
    }

    // Historial: listado por periodo de calendario (Diario / Semanal / Mensual,
    // recorrido con las flechas sin pasar del actual), por fecha de inicio (incluye
    // ciclos interrumpidos). Tocar un ciclo muestra sus datos y su gráfica; las
    // casillas marcan ciclos para imprimirlos en la impresora térmica o enviarlos
    // por correo como PDF con gráfica (bridge/acciones_ciclos.py).
    VentanaFlotante {
        id: ventanaHistorial
        objectName: "ventanaHistorial"
        escala: raiz.escala
        altoTarjeta: 1500
        property string periodo: "dia"
        // fila elegida del listado (null = se muestra el listado)
        property var seleccion: null
        // ciclos por enviar mientras se elige el destino (los marcados, o el abierto)
        property var idsCorreo: []
        property string accionEnCurso: ""      // "imprimir" / "enviar" mientras trabaja
        property string mensaje: ""
        property bool mensajeExito: true
        property bool eligiendoDestino: false
        readonly property bool ocupado: raiz.acciones?.ocupado ?? false
        readonly property var marcados: raiz.historial?.seleccionados ?? []
        readonly property bool correoListo: raiz.acciones?.correoConfigurado ?? false
        readonly property string textoEnviar: raiz.textoEnviarCorreo(correoListo)
        titulo: seleccion ? I18n.t("menu.ciclo_titulo", I18n.lang) + " " + seleccion.numero
                          : I18n.t("menu.ventana_historial", I18n.lang)

        // al abrir: hoy; los filtros conservan la fecha que se está viendo
        function elegir(p) { periodo = p; seleccion = null; mensaje = ""; raiz.historial?.cambiarPeriodo(p) }
        function mover(pasos) { mensaje = ""; raiz.historial?.moverPeriodo(pasos) }
        function volverAlListado() { seleccion = null; mensaje = ""; raiz.historial?.limpiarGrafica() }
        // RCB-07.3: búsqueda inversa por lote o código (teclado en pantalla,
        // modo acción: una sola entrega al Confirmar)
        property string avisoBusqueda: ""
        function pedirBusquedaCarga() {
            mensaje = ""
            avisoBusqueda = ""
            raiz.teclado?.abrirAlfanumericoAccion(
                I18n.t("registro_carga.buscar_titulo", I18n.lang),
                raiz.historial?.busquedaCarga ?? "", 64, false,
                function (texto) {
                    seleccion = null
                    if (!(raiz.historial?.buscarCarga(texto) ?? false))
                        avisoBusqueda = I18n.t("registro_carga.lectura_invalida", I18n.lang)
                })
        }
        function imprimir(ids) {
            mensaje = ""
            accionEnCurso = "imprimir"
            raiz.acciones?.imprimir(ids)
        }
        function pedirDestino(ids) {
            mensaje = ""
            idsCorreo = ids
            eligiendoDestino = true
        }
        function enviar(correo) {
            eligiendoDestino = false
            accionEnCurso = "enviar"
            raiz.acciones?.enviarCorreo(idsCorreo, correo)
        }
        onMostrada: {
            seleccion = null
            avisoBusqueda = ""
            eligiendoDestino = false
            raiz.acciones?.actualizarCorreo()   // config/correo.json se edita a mano por ahora
            periodo = "dia"
            mensaje = ""
            raiz.historial?.consultarHistorial("dia")
        }
        onCerrada: {
            seleccion = null
            eligiendoDestino = false
            mensaje = ""
            raiz.teclado?.cerrar()
            raiz.historial?.limpiarGrafica()
        }

        Connections {
            target: ventanaHistorial.visible ? raiz.acciones : null
            function onAccionTerminada(exito, texto) {
                ventanaHistorial.accionEnCurso = ""
                ventanaHistorial.mensajeExito = exito
                ventanaHistorial.mensaje = texto
            }
        }

        // ---------- listado ----------
        Item {
            anchors.fill: parent
            visible: ventanaHistorial.seleccion === null

            SelectorPeriodo {
                id: selectorHistorial
                width: parent.width
                escala: raiz.escala
                periodo: ventanaHistorial.periodo
                rotulo: raiz.historial?.rotuloPeriodo ?? ""
                esActual: raiz.historial?.esPeriodoActual ?? true
                onElegido: (p) => ventanaHistorial.elegir(p)
                onMovido: (pasos) => ventanaHistorial.mover(pasos)
            }

            // RCB-07.3: «Lote o código» (búsqueda inversa por la carga)
            Item {
                id: filaBusquedaCarga
                objectName: "filaBusquedaCarga"
                anchors.top: selectorHistorial.bottom
                anchors.topMargin: raiz.m(12)
                width: parent.width
                height: Math.max(botonBuscarCarga.height, textoBusquedaCarga.implicitHeight)
                readonly property string buscado: raiz.historial?.busquedaCarga ?? ""
                Text {
                    id: textoBusquedaCarga
                    objectName: "textoBusquedaCarga"
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - botonesBusqueda.width - raiz.m(16)
                    wrapMode: Text.Wrap
                    textFormat: Text.PlainText   // un código con <...> no es marcado
                    text: ventanaHistorial.avisoBusqueda !== "" ? ventanaHistorial.avisoBusqueda
                          : filaBusquedaCarga.buscado !== ""
                            ? I18n.t("registro_carga.buscando", I18n.lang, { texto: filaBusquedaCarga.buscado })
                            : I18n.t("registro_carga.buscar_ayuda", I18n.lang)
                    color: ventanaHistorial.avisoBusqueda !== "" ? Colores.advertenciaTexto
                           : filaBusquedaCarga.buscado !== "" ? Colores.textoPrimario
                                                               : Colores.textoSecundario
                    font.family: Tipografia.familia
                    font.weight: filaBusquedaCarga.buscado !== "" ? Tipografia.pesoSemiBold
                                                                   : Tipografia.pesoMedium
                    font.pixelSize: raiz.fuente(22)
                }
                Row {
                    id: botonesBusqueda
                    anchors.right: parent.right
                    spacing: raiz.m(12)
                    BotonPildora {
                        objectName: "botonQuitarBusquedaCarga"
                        visible: filaBusquedaCarga.buscado !== ""
                        escala: raiz.escala
                        texto: I18n.t("registro_carga.quitar_busqueda", I18n.lang)
                        onPulsado: {
                            ventanaHistorial.avisoBusqueda = ""
                            ventanaHistorial.seleccion = null
                            raiz.historial?.limpiarBusquedaCarga()
                        }
                    }
                    BotonPildora {
                        id: botonBuscarCarga
                        objectName: "botonBuscarCarga"
                        escala: raiz.escala
                        texto: I18n.t("registro_carga.buscar", I18n.lang)
                        onPulsado: ventanaHistorial.pedirBusquedaCarga()
                    }
                }
            }

            ListaCiclos {
                objectName: "listaHistorial"
                anchors.top: filaBusquedaCarga.bottom
                anchors.topMargin: raiz.m(16)
                anchors.bottom: barraAcciones.top
                anchors.bottomMargin: raiz.m(16) + (notaHistorial.visible ? notaHistorial.height + raiz.m(8) : 0)
                width: parent.width
                escala: raiz.escala
                ciclos: raiz.historial?.ciclos ?? []
                seleccionable: true
                marcable: true
                marcados: ventanaHistorial.marcados
                todasMarcadas: raiz.historial?.todosSeleccionados ?? false
                textoResultado: raiz.textoDeResultado
                colorResultado: raiz.colorDeResultado
                onCicloElegido: (fila) => {
                    ventanaHistorial.mensaje = ""
                    ventanaHistorial.seleccion = fila
                    raiz.historial?.cargarGrafica(fila.id, fila.resultado_detalle || fila.resultado || "")
                    raiz.historial?.cargarCarga(fila.id)      // RCB-07.2
                }
                onMarcaAlternada: (id) => raiz.historial?.alternarSeleccion(id)
                onTodasAlternadas: (marcar) => raiz.historial?.seleccionarTodos(marcar)
                AvisoLista { anchors.verticalCenterOffset: raiz.m(28) }
            }
            NotaTruncado {
                id: notaHistorial
                anchors.bottom: barraAcciones.top
                anchors.bottomMargin: raiz.m(12)
            }

            // Acciones sobre los ciclos marcados
            Item {
                id: barraAcciones
                objectName: "barraAccionesHistorial"
                anchors.bottom: parent.bottom
                width: parent.width
                height: raiz.m(64)
                readonly property int cuenta: ventanaHistorial.marcados.length
                Text {
                    objectName: "cuentaMarcados"
                    anchors.verticalCenter: parent.verticalCenter
                    visible: barraAcciones.cuenta > 0
                    text: barraAcciones.cuenta + " " + I18n.t("menu.seleccionados", I18n.lang)
                    color: Colores.textoSecundario
                    font.family: Tipografia.familia
                    font.weight: Tipografia.pesoSemiBold
                    font.pixelSize: raiz.fuente(22)
                }
                Row {
                    anchors.right: parent.right
                    spacing: raiz.m(16)
                    BotonPildora {
                        objectName: "botonEnviarMarcados"
                        escala: raiz.escala
                        texto: ventanaHistorial.textoEnviar
                        habilitado: barraAcciones.cuenta > 0 && !ventanaHistorial.ocupado
                                    && ventanaHistorial.correoListo && raiz.hayDestinoCorreo
                        onPulsado: ventanaHistorial.pedirDestino(ventanaHistorial.marcados)
                    }
                    BotonPildora {
                        objectName: "botonImprimirMarcados"
                        escala: raiz.escala
                        primario: true
                        texto: I18n.t("menu.imprimir", I18n.lang)
                        habilitado: barraAcciones.cuenta > 0 && !ventanaHistorial.ocupado
                        onPulsado: ventanaHistorial.imprimir(ventanaHistorial.marcados)
                    }
                }
            }
        }

        // ---------- ciclo abierto: sus acciones, datos y gráfica ----------
        Item {
            anchors.fill: parent
            visible: ventanaHistorial.seleccion !== null
            BotonPildora {
                id: volverHistorial
                objectName: "botonVolverHistorial"
                escala: raiz.escala
                texto: "‹  " + I18n.t("menu.volver", I18n.lang)
                onPulsado: ventanaHistorial.volverAlListado()
            }
            Row {
                id: accionesCicloHistorial
                anchors.right: parent.right
                spacing: raiz.m(16)
                // horizontal: debajo de Volver, en la columna de datos
                states: State {
                    when: raiz.hz
                    AnchorChanges { target: accionesCicloHistorial; anchors.right: undefined; anchors.left: parent.left }
                    PropertyChanges { accionesCicloHistorial.y: volverHistorial.height + raiz.m(16) }
                }
                BotonPildora {
                    objectName: "botonEnviarCiclo"
                    escala: raiz.escala
                    texto: ventanaHistorial.textoEnviar
                    habilitado: !ventanaHistorial.ocupado && ventanaHistorial.correoListo
                                && raiz.hayDestinoCorreo
                    onPulsado: ventanaHistorial.pedirDestino([ventanaHistorial.seleccion.id])
                }
                BotonPildora {
                    objectName: "botonImprimirCiclo"
                    escala: raiz.escala
                    primario: true
                    texto: I18n.t("menu.imprimir", I18n.lang)
                    habilitado: !ventanaHistorial.ocupado
                    onPulsado: ventanaHistorial.imprimir([ventanaHistorial.seleccion.id])
                }
            }
            DetalleCiclo {
                objectName: "detalleCicloHistorial"
                anchors.top: raiz.hz ? parent.top : volverHistorial.bottom
                anchors.topMargin: raiz.hz ? 0 : raiz.m(24)
                anchors.bottom: parent.bottom
                // horizontal: el aviso va abajo de la columna de datos y no le quita alto a la gráfica
                anchors.bottomMargin: avisoHistorial.visible && !raiz.hz ? avisoHistorial.height + raiz.m(16) : 0
                reservaSuperiorHz: raiz.hz ? accionesCicloHistorial.y + accionesCicloHistorial.height + raiz.m(24) : 0
                width: parent.width
                escala: raiz.escala
                readonly property var c: ventanaHistorial.seleccion ?? ({})
                fecha: raiz.dato(c.fecha)
                hora: raiz.dato(c.hora)
                programa: raiz.dato(c.programa)
                programaNombre: raiz.dato(c.programa_nombre)
                resultadoTexto: raiz.textoDeResultado(c.resultado ?? "")
                resultadoDetalle: c.resultado_detalle ?? ""
                colorResultado: raiz.colorDeResultado(c.resultado ?? "")
                noConforme: c.no_conforme === true   // P4 (D-14.4)
                operador: raiz.dato(c.operador)
                datosGrafica: raiz.historial?.datosGrafica ?? ({ t_min: [], temp_camara: [], temp_ref: [], pres_camara: [] })
                fasesGrafica: raiz.historial?.fasesGrafica ?? []
                terminacionGrafica: raiz.historial?.terminacionGrafica ?? ({})
                graficaDisponible: raiz.historial?.graficaDisponible ?? false
                capaPantallaCompleta: raiz
                carga: raiz.historial?.cargaCiclo ?? ({})      // RCB-07.2
            }
        }

        AvisoAccion {
            id: avisoHistorial
            objectName: "avisoAccionHistorial"
            escala: raiz.escala
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: ventanaHistorial.seleccion === null ? raiz.m(84) : 0
            // horizontal, con un ciclo abierto: a la izquierda, bajo los datos
            states: State {
                when: raiz.hz && ventanaHistorial.seleccion !== null
                AnchorChanges { target: avisoHistorial; anchors.horizontalCenter: undefined; anchors.left: parent.left }
            }
            trabajando: ventanaHistorial.accionEnCurso !== ""
            error: !trabajando && !ventanaHistorial.mensajeExito
            texto: ventanaHistorial.eligiendoDestino ? ""
                 : ventanaHistorial.accionEnCurso === "imprimir" ? I18n.t("menu.imprimiendo", I18n.lang)
                 : ventanaHistorial.accionEnCurso === "enviar" ? I18n.t("menu.enviando", I18n.lang)
                 : ventanaHistorial.mensaje
            onCerrado: ventanaHistorial.mensaje = ""
        }

        SelectorDestino {
            objectName: "selectorDestino"
            anchors.fill: parent
            visible: ventanaHistorial.eligiendoDestino
            escala: raiz.escala
            destinos: raiz.acciones?.destinos ?? []
            teclado: raiz.teclado
            sesionActiva: raiz.sesionActiva
            onElegido: (correo) => ventanaHistorial.enviar(correo)
            onCancelado: ventanaHistorial.eligiendoDestino = false
        }
    }

    // Reportes ya no es una ventana flotante: la tarjeta navega a Pantallas/Reportes.qml
    // (REP-01; Main.qml lo apila al recibir reportesPulsado).

    // ======================= paneles de la campana y de información =======================
    // Los mismos de PantallaPreciclo.qml (PROVISIONALES, sin diseño del diseñador)
    PanelNotificaciones {
        id: panelNotificaciones
        objectName: "panelNotificacionesMenu"
        titulo: I18n.t("notificaciones.titulo", I18n.lang)
        textoCerrar: I18n.t("acciones.cerrar", I18n.lang)
        rotuloAlertas: I18n.t("notificaciones.alertas_avisos", I18n.lang)
        textoSinAlarmas: I18n.t("ciclo.sin_alarmas", I18n.lang)
        alarmas: raiz.puente?.alarms ?? null
        puente: raiz.puente
        comandosSistema: raiz.comandosSistema
    }
    PanelEquipo {
        comandosSistema: raiz.comandosSistema
        id: panelEquipo
        objectName: "panelEquipoMenu"
        titulo: I18n.t("equipo.titulo", I18n.lang)
        textoCerrar: I18n.t("acciones.cerrar", I18n.lang)
        filas: raiz.infoEquipo?.filas ?? []
        sinLectura: I18n.t("sistema.sin_lectura", I18n.lang)
    }
}
