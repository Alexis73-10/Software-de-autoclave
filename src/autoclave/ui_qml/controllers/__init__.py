# Login.qml usa LoginController: se registra (qmlRegisterType al importar) con
# cualquier import de este paquete, para que todo host de Main.qml que ya
# importa los controladores de los teclados lo tenga sin otro import.
from autoclave.ui_qml.controllers import login_controller  # noqa: F401
# Opciones.qml y Main.qml usan OpcionesController (sesión y permisos de OPCIONES).
from autoclave.ui_qml.controllers import opciones_controller  # noqa: F401
from autoclave.ui_qml.controllers import parametros_ciclo_controller  # noqa: F401
# OPCIONES › Mantenimiento (M1, tanda 3).
from autoclave.ui_qml.controllers import mantenimiento_controller  # noqa: F401
# CambioClave.qml usa CambioClaveController (cambio de contraseña obligatorio, T-8).
from autoclave.ui_qml.controllers import cambio_clave_controller  # noqa: F401
# OPCIONES > Entradas / Salidas.
from autoclave.ui_qml.controllers import entradas_salidas_controller  # noqa: F401
# U1 (tanda 5): las pantallas que muestran °C/kPa usan el singleton Unidades.
from autoclave.ui_qml.bridge import unidades_qml  # noqa: F401
# OPCIONES > Parámetros del equipo (P2, tanda 5).
from autoclave.ui_qml.controllers import parametros_equipo_controller  # noqa: F401
# OPCIONES > Usuarios (O2b, tanda 6).
from autoclave.ui_qml.controllers import usuarios_controller  # noqa: F401
# OPCIONES > Fecha y hora (O2c), Información del sistema (O2d), Bitácora (O2e).
from autoclave.ui_qml.controllers import fecha_hora_controller  # noqa: F401
from autoclave.ui_qml.controllers import info_sistema_controller  # noqa: F401
from autoclave.ui_qml.controllers import bitacora_controller  # noqa: F401
# OPCIONES > Mantenimiento > Calibración atmosférica e impresiones (O2f, tanda 6).
from autoclave.ui_qml.controllers import calibracion_atm_controller  # noqa: F401
# OPCIONES > Conectividad (O2g, tanda 6).
from autoclave.ui_qml.controllers import conectividad_controller  # noqa: F401
# OPCIONES > Respaldo (O2h, tanda 6).
from autoclave.ui_qml.controllers import respaldo_controller  # noqa: F401
# OPCIONES > Catálogo de carga (RCB-08, registro de la carga).
from autoclave.ui_qml.controllers import catalogo_carga_controller  # noqa: F401
# OPCIONES > Opciones avanzadas = reasignación de E/S (R8, tanda 8).
from autoclave.ui_qml.controllers import reasignacion_controller  # noqa: F401
# OPCIONES > Opciones avanzadas > Composición de módulos (CMP-13).
from autoclave.ui_qml.controllers import composicion_controller  # noqa: F401
# OPCIONES > Opciones avanzadas > Manejo de ciclos (C9, tanda 9, D9-10).
from autoclave.ui_qml.controllers import manejo_ciclos_controller  # noqa: F401
# OPCIONES > Opciones avanzadas > Cierre de fabricación (modo fábrica, Etapa 5).
from autoclave.ui_qml.controllers import cierre_fabrica_controller  # noqa: F401
# ACT (2-dic): Opciones avanzadas › Actualizar software
from autoclave.ui_qml.controllers import actualizacion_controller  # noqa: F401
