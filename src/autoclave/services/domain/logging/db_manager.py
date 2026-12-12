# services/domain/logging/db_manager.py
#
# Capa de acceso a datos — SQLite
#
# Ruta del archivo:
#   db_manager.py → logging/ → domain/ → services/ → autoclave/ → src/ → raíz
#   => DB en  <raíz>/data/autoclave.db
#
# Tablas:
#   ciclos   — un registro por ciclo ejecutado (metadatos + resultado)
#   lecturas — una fila por lectura de sensores durante el ciclo (ticket)
#   lecturas_grafica — serie de ~1 s para la gráfica de la pantalla de ciclo
#                      en curso (separada del ticket; tiempo monotónico)
#   ciclo_fases — inicio/fin/duración de cada fase de cada ciclo (estimador
#                 de tiempo restante y desplegable "Tiempos")
#   audit_log — bitácora de seguridad y configuración (migración v1,
#               planeacion_backend_autenticacion.md §5.10)

import json
import math
import os
import sqlite3
import logging
import threading
from datetime import datetime
from pathlib import Path
from autoclave.core.runtime import bitacora
from autoclave.core.runtime.nombre_usuario import normalizar_usuario
from autoclave.utils.paths import app_root

logger = logging.getLogger(__name__)

DB_DEFAULT = app_root() / "data" / "autoclave.db"

_SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS ciclos (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    numero_ciclo          INTEGER NOT NULL,
    fecha_inicio          TEXT    NOT NULL,
    fecha_fin             TEXT,
    tipo_ciclo            TEXT    DEFAULT '',
    nombre_ciclo          TEXT    DEFAULT '',
    resultado             TEXT,
    temp_esterilizacion   REAL,
    tiempo_esterilizacion REAL,
    modelo                TEXT    DEFAULT '',
    serie                 TEXT    DEFAULT '',
    version_sw            TEXT    DEFAULT '',
    operador              TEXT    DEFAULT '',
    motivo_fallo          TEXT    DEFAULT ''
);

CREATE TABLE IF NOT EXISTS lecturas (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ciclo_id        INTEGER NOT NULL REFERENCES ciclos(id),
    timestamp_rel   TEXT    NOT NULL,   -- HH:MM:SS desde inicio de ciclo
    timestamp_abs   TEXT    NOT NULL,   -- ISO-8601 absoluto
    fase_codigo     TEXT    NOT NULL,   -- W / H / S / E
    temp_camara     REAL,
    pres_camara     REAL,
    para_imprimir   INTEGER NOT NULL DEFAULT 0   -- 1 = va al ticket
);

CREATE INDEX IF NOT EXISTS idx_lecturas_ciclo
    ON lecturas(ciclo_id);

CREATE INDEX IF NOT EXISTS idx_ciclos_fecha
    ON ciclos(fecha_inicio);

CREATE INDEX IF NOT EXISTS idx_ciclos_numero
    ON ciclos(numero_ciclo);

-- Serie de la gráfica de la pantalla de ciclo en curso. t_s: segundos desde
-- el inicio del ciclo medidos con time.monotonic() (C-01); fase: fase_ciclo.
CREATE TABLE IF NOT EXISTS lecturas_grafica (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ciclo_id        INTEGER NOT NULL REFERENCES ciclos(id),
    t_s             REAL    NOT NULL,
    fase            TEXT    NOT NULL,
    temp_camara     REAL,
    temp_ref        REAL,
    pres_camara     REAL
);

CREATE INDEX IF NOT EXISTS idx_lecturas_grafica_ciclo
    ON lecturas_grafica(ciclo_id, id);

-- Una fila por tramo de fase (fase = fase_ciclo del backend). inicio_s/fin_s
-- en segundos monotónicos desde el inicio del ciclo; fin_s NULL = en curso.
CREATE TABLE IF NOT EXISTS ciclo_fases (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ciclo_id        INTEGER NOT NULL REFERENCES ciclos(id),
    fase            TEXT    NOT NULL,
    inicio_s        REAL    NOT NULL,
    fin_s           REAL,
    duracion_s      REAL
);

CREATE INDEX IF NOT EXISTS idx_ciclo_fases_ciclo
    ON ciclo_fases(ciclo_id);

CREATE TABLE IF NOT EXISTS usuarios (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre   TEXT NOT NULL,
    usuario  TEXT UNIQUE NOT NULL,
    hash_pw  TEXT NOT NULL,
    rol      TEXT DEFAULT 'operador',
    activo   INTEGER DEFAULT 1,
    creado_por      TEXT DEFAULT '',
    creado_en       TEXT DEFAULT '',
    codigo_creacion TEXT DEFAULT '',
    debe_cambiar_clave INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS alarmas_historial (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    codigo               TEXT NOT NULL,
    nivel                TEXT NOT NULL,
    titulo               TEXT NOT NULL,
    origen               TEXT DEFAULT '',
    descripcion_inicial  TEXT NOT NULL,
    descripcion_final    TEXT DEFAULT '',
    valores_json         TEXT DEFAULT '{}',
    aparecida            TEXT NOT NULL,
    resuelta             TEXT,
    reconocida_por       TEXT,
    reconocida_en        TEXT,
    ciclo_id             INTEGER REFERENCES ciclos(id)
);

CREATE INDEX IF NOT EXISTS idx_alarmas_aparecida ON alarmas_historial(aparecida);
"""

# Usuarios semilla (planeacion_backend_autenticacion.md, decisión 5), ambos con
# debe_cambiar_clave. El hash PBKDF2 va precalculado con una sal fija: la
# contraseña semilla es pública y se cambia en el primer login, así que la sal
# fija no expone nada y evita 600 000 iteraciones en cada base nueva.
# U11 (tanda 11, D11-6): se llaman `Admin` e `Ingeniero` (usuario y nombre) y
# nacen con la marca `cuenta_sistema`. Las contraseñas iniciales no cambian.
# LIC-02 (licencia L0): el asistente de instalación obliga a fijar las dos
# (fijar_claves_instalacion); en un equipo ya instalado que conserve una,
# el backend activa el aviso SIS-07 (cuentas_con_clave_semilla).
_USUARIOS_SEMILLA = (
    ("Admin", "Admin", "admin",
     "pbkdf2$600000$244c45ae5ee701d94ead2bfad6339db3$"
     "5abbc82ab1c70a268623cc8f2c774a1733f3851d9a30f9a3fcd835f3afc5a190"),
    ("Ingeniero", "Ingeniero", "ingeniero",
     "pbkdf2$600000$dd26db607bc796ade9d097563e47d0e1$"
     "f8fa605e93fc5e4e035c60d0e07b23a96ca6390830855f36c14cb03a2d609019"),
)

_HASHES_SEMILLA = frozenset(h for *_, h in _USUARIOS_SEMILLA)


def es_clave_semilla(clave: str) -> bool:
    """LIC-02: True si `clave` es la contraseña semilla de cualquiera de las
    dos cuentas del sistema (se verifica contra los hashes; la contraseña en
    claro no está en el código)."""
    from autoclave.backend.contrasenas import verificar_password
    return any(verificar_password(clave, h) for h in sorted(_HASHES_SEMILLA))


# U11: usuario de la semilla anterior a la tanda 11 -> (usuario, nombre) nuevos
# y el rol que debe tener la fila para reconocerla como semilla (SAF-03).
_RENOMBRES_SEMILLA = (("admin", "Admin", "Admin", "admin"),
                      ("ingeniero", "Ingeniero", "Ingeniero", "ingeniero"))


# ── Migraciones numeradas (PRAGMA user_version) ─────────────────────────────
# La base anterior a este mecanismo es v0. Cada migración es atómica (una
# transacción) y registra su versión al terminar. v2: sensores del ciclo (tanda
# planeacion_backend_parametros.md (system_params, entradas mostradas, gráfica).

def _migracion_v1(conn: sqlite3.Connection) -> None:
    """Bitácora audit_log (planeacion_backend_parametros.md §7). `ts` es
    reloj de pared: es un sello de registro, no un temporizador."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS audit_log (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            ts             TEXT NOT NULL,
            usuario        TEXT NOT NULL DEFAULT '',
            rol            TEXT NOT NULL DEFAULT '',
            evento         TEXT NOT NULL,
            entidad        TEXT NOT NULL DEFAULT '',
            valor_anterior TEXT,
            valor_nuevo    TEXT,
            detalle        TEXT
        )""")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_audit_log_evento ON audit_log(evento, entidad)"
    )


def _migracion_v2(conn: sqlite3.Connection) -> None:
    """Sensores del ciclo (tanda 2026-10-14 §1.1, RS-08): asignación de roles
    vigente al inicio (JSON canónico), F0 final y número de programa en
    `ciclos`; temperatura del Principal en `lecturas`; Cámara 2 en la gráfica.
    Aditiva: las filas anteriores quedan con NULL / ''."""
    for tabla, columna, tipo in (
        ("ciclos", "asignacion_sensores", "TEXT DEFAULT ''"),
        ("ciclos", "f0_final", "REAL"),
        ("ciclos", "numero_programa", "INTEGER"),
        ("lecturas", "temp_principal", "REAL"),
        ("lecturas_grafica", "temp_2_camara", "REAL"),
    ):
        columnas = {f[1] for f in conn.execute(f"PRAGMA table_info({tabla})")}
        if columna not in columnas:
            conn.execute(f"ALTER TABLE {tabla} ADD COLUMN {columna} {tipo}")


def _migracion_v3(conn: sqlite3.Connection) -> None:
    """E4 (tanda 2026-10-14; planeacion_arranque_y_modo_sin_bd §7.5): UUID por
    ciclo (idempotencia de la reimportación del respaldo) e instantánea del
    programa con el que corrió (JSON). Índice UNIQUE sobre numero_ciclo, solo
    si no hay duplicados: con duplicados se registran y NO se crea (migración
    no destructiva)."""
    columnas = {f[1] for f in conn.execute("PRAGMA table_info(ciclos)")}
    for columna, tipo in (("uuid", "TEXT"), ("programa_json", "TEXT")):
        if columna not in columnas:
            conn.execute(f"ALTER TABLE ciclos ADD COLUMN {columna} {tipo}")
    duplicados = conn.execute(
        "SELECT numero_ciclo, COUNT(*) FROM ciclos GROUP BY numero_ciclo HAVING COUNT(*) > 1"
    ).fetchall()
    if duplicados:
        logger.error("Migración v3: números de ciclo duplicados %s; no se crea el índice UNIQUE",
                     [tuple(d) for d in duplicados])
        return
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_ciclos_numero_unico ON ciclos(numero_ciclo)")


# v2 la toma la tanda 2026-10-14 (sensores del ciclo); lo que estaba previsto
# para planeacion_backend_parametros.md pasa a v3 o posterior. Las versiones
# son secuenciales: no se deja ningún hueco.
def _migracion_v4(conn: sqlite3.Connection) -> None:
    """RB-03.7 (T10): audit_log es de solo anexar. UPDATE y DELETE abortan."""
    for accion in ("UPDATE", "DELETE"):
        conn.execute(
            f"CREATE TRIGGER IF NOT EXISTS audit_log_sin_{accion.lower()} "
            f"BEFORE {accion} ON audit_log "
            "BEGIN SELECT RAISE(ABORT, 'audit_log es de solo anexar'); END")


def _migracion_v5(conn: sqlite3.Connection) -> None:
    """M1 (tanda 3): registro de mantenimientos realizados. `fecha` es la fecha
    de calendario (reloj de pared) y `ciclos` el contador persistente de ciclos
    en ese momento. Solo se anexan filas (la corrección es un registro nuevo)."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS mantenimientos (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha         TEXT NOT NULL,
            usuario       TEXT NOT NULL DEFAULT '',
            tipo          TEXT NOT NULL DEFAULT '',
            observaciones TEXT NOT NULL DEFAULT '',
            ciclos        INTEGER
        )""")
    for accion in ("UPDATE", "DELETE"):
        conn.execute(
            f"CREATE TRIGGER IF NOT EXISTS mantenimientos_sin_{accion.lower()} "
            f"BEFORE {accion} ON mantenimientos "
            "BEGIN SELECT RAISE(ABORT, 'mantenimientos es de solo anexar'); END")


def _migracion_v6(conn: sqlite3.Connection) -> None:
    """O1 (tanda 3): operador que inició cada ciclo. La columna `operador`
    existe desde el esquema original, pero nada la llenaba; se garantiza en
    bases creadas antes de ella y se deja la versión. Los ciclos anteriores
    conservan '' (la UI muestra "—": sin operador registrado)."""
    columnas = {f[1] for f in conn.execute("PRAGMA table_info(ciclos)")}
    if "operador" not in columnas:
        conn.execute("ALTER TABLE ciclos ADD COLUMN operador TEXT DEFAULT ''")


def _migracion_v7(conn: sqlite3.Connection) -> None:
    """I4 (tanda 6; planeacion_i18n.md §3.10): parámetros de la alarma del
    fallo del ciclo, en JSON, para presentar el motivo en cualquier idioma y
    unidad. `motivo_fallo` (texto en español) y `codigo_fallo` no cambian; los
    ciclos anteriores quedan con '' (se muestran como antes)."""
    columnas = {f[1] for f in conn.execute("PRAGMA table_info(ciclos)")}
    if "valores_fallo" not in columnas:
        conn.execute("ALTER TABLE ciclos ADD COLUMN valores_fallo TEXT DEFAULT ''")


def _migracion_v8(conn: sqlite3.Connection) -> None:
    """O2a (tanda 6; planeacion_opciones.md v4 §3.2): parámetros del equipo.
    `global_params.json` es la fuente de los valores de fábrica; aquí queda el
    valor vigente de cada uno, con el defecto, el mínimo y el máximo con que
    se validó, y quién y cuándo lo cambió por última vez ('' / NULL si nunca).
    El historial completo de cambios está en audit_log (param_sistema_cambio)."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS system_params (
            clave      TEXT PRIMARY KEY,
            valor      TEXT NOT NULL,
            defecto    TEXT,
            minimo     REAL,
            maximo     REAL,
            usuario    TEXT DEFAULT '',
            fecha      TEXT
        )
    """)


def _migracion_v9(conn: sqlite3.Connection) -> None:
    """O2b (tanda 6; planeacion_opciones.md v4 §3.6): operadores, separados de
    `usuarios`, identificados por nombre y sin contraseña. Nunca se borran
    (trazabilidad): se desactivan. El nombre es único sin distinguir
    mayúsculas (se compara con casefold() en Python, como `usuarios`)."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS operadores (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre     TEXT UNIQUE NOT NULL,
            activo     INTEGER NOT NULL DEFAULT 1,
            creado_por TEXT DEFAULT '',
            creado_en  TEXT DEFAULT ''
        )""")
    conn.execute("CREATE TRIGGER IF NOT EXISTS operadores_sin_delete BEFORE DELETE ON operadores "
                 "BEGIN SELECT RAISE(ABORT, 'operadores no se borran'); END")
    conn.execute("CREATE TRIGGER IF NOT EXISTS usuarios_sin_delete BEFORE DELETE ON usuarios "
                 "BEGIN SELECT RAISE(ABORT, 'usuarios no se borran'); END")


def _migracion_v10(conn: sqlite3.Connection) -> None:
    """D8-2.14 (tanda 8, Q1-P5): líneas de aviso del pie del ticket, en JSON
    ({"sin_datos_s": segundos, "avisos": [texto, ...]}), para que la
    reimpresión sea idéntica al ticket impreso en vivo. Los ciclos anteriores
    quedan con '' (se reimprimen como antes, sin esas líneas)."""
    columnas = {f[1] for f in conn.execute("PRAGMA table_info(ciclos)")}
    if "avisos_ticket" not in columnas:
        conn.execute("ALTER TABLE ciclos ADD COLUMN avisos_ticket TEXT DEFAULT ''")


def _marcar_cuentas_sistema(conn: sqlite3.Connection) -> None:
    """U11 (D11-6.5): `admin`->`Admin` e `ingeniero`->`Ingeniero` solo en las
    filas semilla (creado_por='semilla'), con la marca `cuenta_sistema`.
    Conserva id, contraseña, debe_cambiar_clave, activo y rol; no toca la
    auditoría ni los ciclos (quedan con el nombre anterior) y agrega una fila
    `usuario_renombrado` por cuenta renombrada. Idempotente: una fila ya
    renombrada y marcada no cambia. Si otro usuario choca sin distinguir
    mayúsculas con el nombre nuevo, la semilla no se renombra (queda en el log
    para decisión de Cristian Cubides) pero sí se marca: la protección va por la marca,
    no por el texto. SAF-03: la fila debe tener además el rol de la semilla
    (`admin` / `ingeniero`); si no lo tiene, no se renombra ni se marca y queda
    en el log (pregunta para Cristian Cubides).
    Nota: una futura migración que renombre una cuenta ya marcada tendrá que
    soltar y volver a crear el trigger usuarios_cuenta_sistema_protegida."""
    filas = [dict(f) for f in conn.execute(
        "SELECT id, usuario, nombre, rol, creado_por, cuenta_sistema FROM usuarios")]
    for viejo, nuevo, nombre_nuevo, rol in _RENOMBRES_SEMILLA:
        semillas = [f for f in filas if f["creado_por"] == "semilla"
                    and normalizar_usuario(f["usuario"]) == normalizar_usuario(viejo)]
        if len(semillas) != 1:
            if semillas:
                logger.error("Migración v11: %d filas semilla para '%s' (%s); no se tocan",
                             len(semillas), viejo, [f["usuario"] for f in semillas])
            continue
        semilla = semillas[0]
        if semilla["rol"] != rol:
            logger.warning("Migración v11: la fila semilla '%s' tiene el rol '%s' (se esperaba "
                           "'%s'); no se renombra ni se marca (pregunta para Cristian Cubides)",
                           semilla["usuario"], semilla["rol"], rol)
            continue
        choques = [f["usuario"] for f in filas
                   if f["id"] != semilla["id"]
                   and normalizar_usuario(f["usuario"]) == normalizar_usuario(nuevo)]
        if choques:
            logger.warning("Migración v11: la cuenta semilla '%s' no se renombra a '%s' porque "
                           "choca sin distinguir mayúsculas con %s (pregunta para Cristian Cubides)",
                           semilla["usuario"], nuevo, choques)
        elif (semilla["usuario"], semilla["nombre"]) != (nuevo, nombre_nuevo):
            conn.execute("UPDATE usuarios SET usuario=?, nombre=? WHERE id=?",
                         (nuevo, nombre_nuevo, semilla["id"]))
            conn.execute(_SQL_AUDITORIA, _fila_auditoria(
                "usuario_renombrado", usuario="sistema", entidad=nuevo,
                valor_anterior={"usuario": semilla["usuario"], "nombre": semilla["nombre"]},
                valor_nuevo={"usuario": nuevo, "nombre": nombre_nuevo},
                detalle={"origen": "migracion_v11"}))
            logger.info("Migración v11: '%s' renombrada a '%s'", semilla["usuario"], nuevo)
        if not semilla["cuenta_sistema"]:
            conn.execute("UPDATE usuarios SET cuenta_sistema=1 WHERE id=?", (semilla["id"],))


def _migracion_v11(conn: sqlite3.Connection) -> None:
    """U11 (tanda 11, D11-6): cuentas del sistema. Columna `cuenta_sistema`
    (marca persistente), renombre de las semillas y triggers que protegen las
    filas marcadas: no cambian de id, usuario, nombre, rol ni creado_por, no se
    desactivan y la marca no se pone ni se quita después (borrar ya lo prohíbe
    la v9; INSERT/UPDATE OR REPLACE también, porque DbManager activa
    `recursive_triggers` en su conexión, SAF-02). Sí se cambian la contraseña
    y debe_cambiar_clave. Los triggers se crean después del renombre."""
    columnas = {f[1] for f in conn.execute("PRAGMA table_info(usuarios)")}
    if "cuenta_sistema" not in columnas:
        conn.execute("ALTER TABLE usuarios ADD COLUMN cuenta_sistema INTEGER NOT NULL DEFAULT 0")
    _marcar_cuentas_sistema(conn)
    conn.execute(
        "CREATE TRIGGER IF NOT EXISTS usuarios_cuenta_sistema_protegida "
        "BEFORE UPDATE ON usuarios WHEN OLD.cuenta_sistema = 1 AND ("
        " NEW.id IS NOT OLD.id OR NEW.creado_por IS NOT OLD.creado_por"
        " OR NEW.usuario IS NOT OLD.usuario OR NEW.nombre IS NOT OLD.nombre"
        " OR NEW.rol IS NOT OLD.rol OR (OLD.activo = 1 AND NEW.activo IS NOT 1)) "
        "BEGIN SELECT RAISE(ABORT, 'cuenta del sistema protegida'); END")
    conn.execute(
        "CREATE TRIGGER IF NOT EXISTS usuarios_marca_sistema_inmutable "
        "BEFORE UPDATE OF cuenta_sistema ON usuarios "
        "WHEN NEW.cuenta_sistema IS NOT OLD.cuenta_sistema "
        "BEGIN SELECT RAISE(ABORT, 'la marca de cuenta del sistema no cambia'); END")
    conn.execute(
        "CREATE TRIGGER IF NOT EXISTS usuarios_marca_sistema_solo_semilla "
        "BEFORE INSERT ON usuarios "
        "WHEN NEW.cuenta_sistema IS NOT 0 AND NEW.creado_por IS NOT 'semilla' "
        "BEGIN SELECT RAISE(ABORT, 'solo las semillas son cuentas del sistema'); END")


def _migracion_v12(conn: sqlite3.Connection) -> None:
    """Instalación por automatización: identidad original del equipo en
    `ciclos` (`serie_original`, `modelo_original`). Aditiva e idempotente, sin
    DEFAULT: las filas anteriores y las de fabricación quedan en NULL."""
    columnas = {f[1] for f in conn.execute("PRAGMA table_info(ciclos)")}
    for columna in ("serie_original", "modelo_original"):
        if columna not in columnas:
            conn.execute(f"ALTER TABLE ciclos ADD COLUMN {columna} TEXT")


def _migracion_v13(conn: sqlite3.Connection) -> None:
    """T30-03 (tanda 30): eliminar un usuario sin borrarlo. Columna
    `eliminado` (0/1): el usuario eliminado no aparece en la lista, no inicia
    sesión ni cuenta en las reglas, pero su fila queda (trazabilidad, y su
    nombre de usuario no se reutiliza). Triggers: no se restaura (eliminado,
    activo y usuario quedan fijos) y una cuenta del sistema no se elimina.
    Aditiva e idempotente."""
    columnas = {f[1] for f in conn.execute("PRAGMA table_info(usuarios)")}
    if "eliminado" not in columnas:
        conn.execute("ALTER TABLE usuarios ADD COLUMN eliminado INTEGER NOT NULL DEFAULT 0")
    conn.execute(
        "CREATE TRIGGER IF NOT EXISTS usuarios_eliminado_irreversible "
        "BEFORE UPDATE ON usuarios WHEN OLD.eliminado = 1 AND ("
        " NEW.eliminado IS NOT 1 OR NEW.activo IS NOT 0 OR NEW.usuario IS NOT OLD.usuario) "
        "BEGIN SELECT RAISE(ABORT, 'un usuario eliminado no se restaura'); END")
    conn.execute(
        "CREATE TRIGGER IF NOT EXISTS usuarios_sistema_no_se_elimina "
        "BEFORE UPDATE OF eliminado ON usuarios "
        "WHEN OLD.cuenta_sistema = 1 AND NEW.eliminado IS NOT 0 "
        "BEGIN SELECT RAISE(ABORT, 'cuenta del sistema protegida'); END")


def _migracion_v14(conn: sqlite3.Connection) -> None:
    """ENT-07 (tanda 31): `fecha_resultado`, hora del resultado del ciclo
    (fallo, cancelación o COMPLETADO). `fecha_fin` pasa a ser la hora de la
    entrega de la cámara o de la confirmación. Aditiva e idempotente, sin
    DEFAULT: las filas anteriores quedan en NULL (resultado y fin a la vez)."""
    columnas = {f[1] for f in conn.execute("PRAGMA table_info(ciclos)")}
    if "fecha_resultado" not in columnas:
        conn.execute("ALTER TABLE ciclos ADD COLUMN fecha_resultado TEXT")


def _migracion_v15(conn: sqlite3.Connection) -> None:
    """RCB-05 (registro de la carga con lector, 19-nov): catálogo código →
    nombre (`catalogo_carga`, baja lógica), carga de cada ciclo
    (`ciclo_carga`, una fila por código con su cantidad y la copia del nombre
    al iniciar), lote del ciclo (`ciclos.lote_carga`) y el modo de impresión
    vigente al iniciar (`ciclos.impresion_carga`, RCB-06.4). Aditiva e
    idempotente; las filas anteriores quedan en NULL (sin carga)."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS catalogo_carga ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " codigo TEXT UNIQUE NOT NULL,"
        " nombre TEXT NOT NULL,"
        " activo INTEGER NOT NULL DEFAULT 1,"
        " creado TEXT, modificado TEXT, modificado_por TEXT)")
    conn.execute("CREATE TRIGGER IF NOT EXISTS catalogo_carga_sin_delete BEFORE DELETE ON catalogo_carga "
                 "BEGIN SELECT RAISE(ABORT, 'el catálogo de carga no se borra'); END")
    columnas = {f[1] for f in conn.execute("PRAGMA table_info(ciclos)")}
    for columna in ("lote_carga", "impresion_carga"):
        if columna not in columnas:
            conn.execute(f"ALTER TABLE ciclos ADD COLUMN {columna} TEXT")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS ciclo_carga ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " ciclo_id INTEGER NOT NULL REFERENCES ciclos(id),"
        " codigo TEXT NOT NULL,"
        " nombre TEXT,"
        " en_catalogo INTEGER NOT NULL,"
        " cantidad INTEGER NOT NULL,"
        " manual INTEGER NOT NULL DEFAULT 0,"
        " orden INTEGER NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ciclo_carga_ciclo ON ciclo_carga(ciclo_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ciclo_carga_codigo ON ciclo_carga(codigo)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ciclos_lote_carga ON ciclos(lote_carga)")


def _migracion_v17(conn: sqlite3.Connection) -> None:
    """TIR-07 (tirilla con las entradas mostradas, 2-dic): por ciclo, la lista
    de columnas del ticket fijada al iniciar (`ciclos.columnas_ticket`, JSON:
    clave, tipo, nombre de pantalla y si es la Principal) y, por lectura, el
    valor de cada columna (`lecturas.valor_1..valor_3`). Aditiva e idempotente,
    sin DEFAULT: los ciclos y lecturas anteriores quedan en NULL y se
    reimprimen con la Principal y la presión de cámara."""
    columnas = {f[1] for f in conn.execute("PRAGMA table_info(ciclos)")}
    if "columnas_ticket" not in columnas:
        conn.execute("ALTER TABLE ciclos ADD COLUMN columnas_ticket TEXT")
    columnas = {f[1] for f in conn.execute("PRAGMA table_info(lecturas)")}
    for columna in ("valor_1", "valor_2", "valor_3"):
        if columna not in columnas:
            conn.execute(f"ALTER TABLE lecturas ADD COLUMN {columna} REAL")


def _columnas_ticket_json(columnas) -> str | None:
    """TIR-07: texto JSON de la lista de columnas del ticket, o None si no es
    válida (un respaldo dañado no escribe columnas inválidas: el ciclo se
    reimprime con la Principal y la presión). Nunca lanza."""
    try:
        from autoclave.services.domain.logging.ticket_formatter import columnas_validas
        if columnas_validas(columnas) is None:
            return None
        return json.dumps(columnas, ensure_ascii=False, allow_nan=False)
    except Exception:
        return None


def _redondear(v):
    return round(v, 2) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


# Modo fábrica (DF-01): valores de estado_fabrica.estado
ESTADO_FABRICA = "FABRICA"
ESTADO_ENTREGADO = "ENTREGADO"
EVENTO_EQUIPO_INSTALADO = "equipo_instalado"
# D-12: única fila nueva de la bitácora tras el cierre de fabricación (Etapa 5)
EVENTO_EQUIPO_LIBERADO = "equipo_liberado_fabrica"

# Hay una base «usada» (DF-02, condición 3): ciclos o una fila equipo_instalado
_SQL_BASE_USADA = ("SELECT EXISTS (SELECT 1 FROM ciclos) OR EXISTS "
                   "(SELECT 1 FROM audit_log WHERE evento = 'equipo_instalado')")


def _migracion_v16(conn: sqlite3.Connection) -> None:
    """Modo fábrica, Etapa 1 (DF-01): estado del equipo FÁBRICA → ENTREGADO en
    un solo sentido. Una sola fila (id = 1); sin fila = ENTREGADO. La fila no
    se borra y una fila ENTREGADO no cambia; FÁBRICA no entra en una base con
    ciclos o con equipo_instalado (defensa en profundidad de DF-02, que el
    asistente ya comprueba). Una base ya usada (equipo instalado antes de esta
    versión, P-01) queda en ENTREGADO; una base nueva y vacía, sin fila (la
    escribe el asistente). Idempotente."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS estado_fabrica ("
        " id INTEGER PRIMARY KEY CHECK (id = 1),"
        " estado TEXT NOT NULL CHECK (estado IN ('FABRICA', 'ENTREGADO')),"
        " fecha_liberacion TEXT,"
        " hash_paquete TEXT,"
        " creado TEXT NOT NULL)")
    conn.execute("CREATE TRIGGER IF NOT EXISTS estado_fabrica_sin_delete "
                 "BEFORE DELETE ON estado_fabrica "
                 "BEGIN SELECT RAISE(ABORT, 'estado_fabrica no se borra'); END")
    conn.execute("CREATE TRIGGER IF NOT EXISTS estado_fabrica_entregado_inmutable "
                 "BEFORE UPDATE ON estado_fabrica WHEN OLD.estado = 'ENTREGADO' "
                 "BEGIN SELECT RAISE(ABORT, 'un equipo entregado no cambia de estado'); END")
    conn.execute("CREATE TRIGGER IF NOT EXISTS estado_fabrica_solo_base_nueva "
                 "BEFORE INSERT ON estado_fabrica WHEN NEW.estado = 'FABRICA' AND ("
                 + _SQL_BASE_USADA + ") "
                 "BEGIN SELECT RAISE(ABORT, 'FABRICA solo en una base sin uso'); END")
    hay_fila = conn.execute("SELECT EXISTS (SELECT 1 FROM estado_fabrica)").fetchone()[0]
    if not hay_fila and conn.execute(_SQL_BASE_USADA).fetchone()[0]:
        conn.execute("INSERT INTO estado_fabrica (id, estado, creado) VALUES (1, ?, ?)",
                     (ESTADO_ENTREGADO, datetime.now().isoformat(timespec="seconds")))


def _avisos_con_corte(texto) -> str:
    """ENT-07: `avisos_ticket` (JSON) con el aviso de entrega no registrada
    por corte de energía agregado una vez. Nunca lanza."""
    from autoclave.services.domain.logging.ticket_formatter import (
        CLAVE_ENTREGA_NO_REGISTRADA, leer_avisos_ticket)
    sin_datos_s, avisos = leer_avisos_ticket(texto)
    if not any(isinstance(a, dict) and a.get("clave") == CLAVE_ENTREGA_NO_REGISTRADA
               for a in avisos):
        avisos = [*avisos, {"clave": CLAVE_ENTREGA_NO_REGISTRADA}]
    return _valores_fallo_json({"sin_datos_s": sin_datos_s, "avisos": avisos})


def _lote_e_impresion(carga) -> tuple:
    """(lote_carga, impresion_carga) para la fila del ciclo; (None, None) sin carga."""
    if not isinstance(carga, dict) or not carga.get("lote"):
        return (None, None)
    return (str(carga["lote"]), str(carga.get("impresion") or "") or None)


def _carga_de_respaldo(carga) -> dict | None:
    """RCB-04.4: carga del encabezado del respaldo, revisada con las mismas
    reglas que el inicio (un respaldo dañado no escribe una carga inválida:
    se descarta con aviso en el log y el ciclo se importa igual). Nunca lanza."""
    if carga is None:
        return None
    try:
        from autoclave.core.runtime import registro_carga as rc
        elementos = carga.get("elementos") or []
        validada = rc.validar_carga({"lote": carga.get("lote"),
                                     "elementos": [{"codigo": e.get("codigo"),
                                                    "cantidad": e.get("cantidad"),
                                                    "manual": e.get("manual") is True}
                                                   for e in elementos]})
        if validada is None:
            return None
        nombres = {e.get("codigo"): e.get("nombre") for e in elementos}
        salida = []
        for e in validada["elementos"]:
            nombre = nombres.get(e["codigo"])
            nombre = nombre if isinstance(nombre, str) and nombre else None
            salida.append({**e, "nombre": nombre, "en_catalogo": nombre is not None})
        return {"lote": validada["lote"], "impresion": carga.get("impresion"),
                "elementos": salida}
    except Exception:
        logger.exception("Respaldo con una carga ilegible: se importa el ciclo sin carga")
        return None


def _valores_fallo_json(valores) -> str:
    """'' sin parámetros; JSON (sin NaN) si los hay. Nunca lanza."""
    if not isinstance(valores, dict) or not valores:
        return ""
    try:
        return json.dumps(valores, ensure_ascii=False, allow_nan=False, default=str)
    except (TypeError, ValueError):
        return ""


def _f0_respaldo(valor):
    """F0 de un registro del respaldo: número finito o None (nunca lanza)."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return float(valor) if math.isfinite(valor) else None


def _migracion_v18(conn: sqlite3.Connection) -> None:
    """F0E-03 (12-dic): `ciclos.f0_exposicion`, el F0 de Calentamiento y
    Esterilización (criterio de fin con F0). `f0_final` pasa a ser el F0 total
    del ciclo (todas las fases). Aditiva: las filas anteriores quedan NULL."""
    columnas = {f[1] for f in conn.execute("PRAGMA table_info(ciclos)")}
    if "f0_exposicion" not in columnas:
        conn.execute("ALTER TABLE ciclos ADD COLUMN f0_exposicion REAL")


_MIGRACIONES = (
    (1, _migracion_v1),
    (2, _migracion_v2),
    (3, _migracion_v3),
    (4, _migracion_v4),
    (5, _migracion_v5),
    (6, _migracion_v6),
    (7, _migracion_v7),
    (8, _migracion_v8),
    (9, _migracion_v9),
    (10, _migracion_v10),
    (11, _migracion_v11),
    (12, _migracion_v12),
    (13, _migracion_v13),
    (14, _migracion_v14),
    (15, _migracion_v15),
    (16, _migracion_v16),
    (17, _migracion_v17),
    (18, _migracion_v18),
)

ESQUEMA_VERSION = _MIGRACIONES[-1][0]


class BdBloqueadaError(RuntimeError):
    """Existe la marca BD_BLOQUEADA (T8, §7.7)."""


def marca_bd_bloqueada(db_path: Path = DB_DEFAULT) -> Path:
    return Path(db_path).parent / "BD_BLOQUEADA"


def es_base_corrupta(error: Exception) -> bool:
    """True si el error de SQLite indica un archivo corrupto o que no es una
    base (no un bloqueo ni un error de E/S transitorio)."""
    if not isinstance(error, sqlite3.DatabaseError) or isinstance(error, sqlite3.OperationalError):
        return False
    texto = str(error).lower()
    return "not a database" in texto or "malformed" in texto


def apartar_base_corrupta(db_path: Path = DB_DEFAULT, ahora: datetime | None = None) -> Path:
    """§7.7: la base corrupta no se borra ni se sobrescribe. Se renombra a
    `autoclave.db.corrupta-<fecha>` y se deja la marca BD_BLOQUEADA, que
    impide crear una base nueva y sembrar admin. Devuelve la ruta nueva."""
    db_path = Path(db_path)
    sello = (ahora or datetime.now()).strftime("%Y%m%d-%H%M%S")
    destino = db_path.with_name(f"{db_path.name}.corrupta-{sello}")
    # TMG-06 de T8: la marca va primero; si un archivo no se puede mover, el
    # bloqueo ya rige y no se crea una base nueva junto a restos de la corrupta
    marca = marca_bd_bloqueada(db_path)
    marca.write_text(
        f"Base de datos corrupta apartada en {destino.name} ({sello}).\n"
        "No se crea una base nueva hasta que un técnico revise y borre este archivo.\n",
        encoding="utf-8")
    for sufijo in ("-wal", "-shm", "-journal"):
        extra = db_path.with_name(db_path.name + sufijo)
        if extra.exists():
            os.replace(extra, destino.with_name(destino.name + sufijo))
    os.replace(db_path, destino)
    return destino


_SQL_AUDITORIA = ("INSERT INTO audit_log (ts, usuario, rol, evento, entidad,"
                  " valor_anterior, valor_nuevo, detalle) VALUES (?,?,?,?,?,?,?,?)")


def _fila_auditoria(evento: str, usuario: str = "", rol: str = "", entidad: str = "",
                    valor_anterior=None, valor_nuevo=None, detalle: dict | None = None) -> tuple:
    """Parámetros de _SQL_AUDITORIA: anterior/nuevo como texto (JSON si no
    son str) y `detalle` como JSON."""
    def texto(v):
        if v is None or isinstance(v, str):
            return v
        return json.dumps(v, ensure_ascii=False)

    return (datetime.now().isoformat(timespec="seconds"), usuario or "", rol or "",
            evento, entidad or "", texto(valor_anterior), texto(valor_nuevo),
            json.dumps(detalle, ensure_ascii=False) if detalle else None)


def _al_log_de_desarrollo(evento: str, motivo: str, usuario: str = "", entidad: str = "",
                          detalle=None) -> None:
    """BIT-04 (tanda 17): un evento que no va a audit_log queda en el log de
    desarrollo (como D9-6)."""
    logger.info("audit_log (%s, no se registra): %s usuario=%s entidad=%s detalle=%s",
                motivo, evento, usuario or "", entidad or "", detalle)


class DbManager:
    """
    Singleton de acceso a la base de datos SQLite.

    Thread-safe mediante un Lock interno.
    Usar context manager para operaciones de escritura:

        with db:
            db.insertar_lectura(...)
    """

    def __init__(self, db_path: Path = DB_DEFAULT):
        self._path = Path(db_path)
        # T8 (§7.7, BD-06): tras detectar una base corrupta no se crea otra
        # (ni se siembra admin) hasta que un técnico retire la marca
        marca = marca_bd_bloqueada(self._path)
        if marca.exists():
            raise BdBloqueadaError(
                f"Base de datos bloqueada por {marca.name}: requiere intervención de un técnico")
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        # BIT-02 (tanda 17): `() -> bool`; con True no se escribe nada en
        # audit_log (instalación no terminada). Lo fija el backend.
        self.instalacion_en_curso = None
        self._conn = sqlite3.connect(
            str(self._path),
            check_same_thread=False,   # protegido por Lock manual
            timeout=10.0,              # espera un bloqueo de otro proceso (TMG-03 de T3)
        )
        self._conn.row_factory = sqlite3.Row
        # SAF-02 (U11): con recursive_triggers, el borrado implícito de
        # INSERT/UPDATE OR REPLACE dispara los triggers DELETE (usuarios_sin_delete,
        # audit_log_sin_delete, ...); sin él, REPLACE borraría una fila protegida
        self._conn.execute("PRAGMA recursive_triggers = ON")
        try:
            self._verificar_integridad()
            self._apply_schema()
            self.seed_admin_if_empty()
        except Exception:
            # sin conexión abierta: en Windows impediría renombrar la base corrupta
            self._conn.close()
            raise
        logger.info("SQLite iniciado: %s", self._path)

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------

    def _verificar_integridad(self):
        """A2 (tanda 3): sin UPS, un corte puede dejar la base dañada. Se fija
        `synchronous = FULL` (cada commit se fuerza a disco, también en WAL) y
        se revisa la integridad al abrir. Si falla se lanza DatabaseError
        "malformed": el arranque aparta la base y opera sin BD con alarma."""
        self._conn.execute("PRAGMA synchronous = FULL")
        resultado = [fila[0] for fila in self._conn.execute("PRAGMA quick_check")]
        if resultado != ["ok"]:
            raise sqlite3.DatabaseError(
                "database disk image is malformed: quick_check: " + "; ".join(map(str, resultado[:3])))

    def _apply_schema(self):
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()
            self._migrate()
            self._migrar_versiones()

    def _migrate(self):
        """Migraciones aditivas para bases de datos creadas antes de que
        existiera esta columna — no toca datos existentes."""
        try:
            self._conn.execute(
                "ALTER TABLE ciclos ADD COLUMN motivo_fallo TEXT DEFAULT ''"
            )
            self._conn.commit()
        except sqlite3.OperationalError:
            pass  # la columna ya existe
        # Auditoría de creación de usuarios (planeacion_nuevo_usuario.md, D-08/D-12)
        for columna in ("creado_por", "creado_en", "codigo_creacion"):
            try:
                self._conn.execute(
                    f"ALTER TABLE usuarios ADD COLUMN {columna} TEXT DEFAULT ''"
                )
                self._conn.commit()
            except sqlite3.OperationalError:
                pass  # la columna ya existe
        # Cambio de contraseña obligatorio (planeacion_backend_autenticacion.md, decisión 5)
        try:
            self._conn.execute(
                "ALTER TABLE usuarios ADD COLUMN debe_cambiar_clave INTEGER DEFAULT 0"
            )
            self._conn.commit()
        except sqlite3.OperationalError:
            pass  # la columna ya existe
        # Código de alarma del fallo del ciclo (alarmas Parte A)
        try:
            self._conn.execute(
                "ALTER TABLE ciclos ADD COLUMN codigo_fallo TEXT DEFAULT ''"
            )
            self._conn.commit()
        except sqlite3.OperationalError:
            pass  # la columna ya existe

    def _migrar_versiones(self):
        """Aplica en orden las migraciones numeradas pendientes. Si una falla,
        se revierte entera y la versión no avanza."""
        actual = self._conn.execute("PRAGMA user_version").fetchone()[0]
        for version, migracion in _MIGRACIONES:
            if version <= actual:
                continue
            try:
                self._conn.execute("BEGIN IMMEDIATE")   # TMG-03 de T3
                migracion(self._conn)
                self._conn.execute(f"PRAGMA user_version = {int(version)}")
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                logger.exception("Migración v%d fallida", version)
                raise
            logger.info("Base de datos migrada a v%d", version)

    def get_version_esquema(self) -> int:
        with self._lock:
            return self._conn.execute("PRAGMA user_version").fetchone()[0]

    # ------------------------------------------------------------------
    # Bitácora (audit_log)
    # ------------------------------------------------------------------

    def registrar_auditoria(
        self,
        evento: str,
        usuario: str = "",
        rol: str = "",
        entidad: str = "",
        valor_anterior=None,
        valor_nuevo=None,
        detalle: dict | None = None,
    ) -> int:
        """Inserta una fila en audit_log. Los valores anterior y nuevo se
        guardan como texto (JSON si no son str); `detalle`, como JSON."""
        fila = _fila_auditoria(evento, usuario, rol, entidad, valor_anterior, valor_nuevo, detalle)
        motivo = self._motivo_no_registrar(evento)
        if motivo:
            _al_log_de_desarrollo(evento, motivo, usuario, entidad, detalle)
            return 0
        with self._lock:
            cur = self._conn.execute(_SQL_AUDITORIA, fila)
            self._conn.commit()
            return cur.lastrowid

    def registrar_auditoria_lote(self, filas: list[dict]) -> list[int]:
        """X9 (tanda 9, D9-13.3 SAF-01): varias filas de audit_log en UNA
        transacción, todas o ninguna (p. ej. el cambio de un parámetro y su
        arrastre automático). Cada fila es un dict con los argumentos de
        `registrar_auditoria`. Si cualquiera falla (valor no serializable,
        error de SQLite), se deshace todo y se relanza la excepción."""
        if not filas:
            return []
        ids: list[int] = []
        with self._lock:
            try:
                # las filas se preparan antes de abrir la transacción: un valor
                # no serializable no llega a tomar el bloqueo de escritura
                preparadas = [_fila_auditoria(**f) for f in filas]
                retenidas = [(f, self._motivo_no_registrar(f.get("evento", ""))) for f in filas]
                for f, motivo in retenidas:
                    if motivo:
                        _al_log_de_desarrollo(f.get("evento", ""), motivo, f.get("usuario", ""),
                                              f.get("entidad", ""), f.get("detalle"))
                preparadas = [p for p, (_, motivo) in zip(preparadas, retenidas) if not motivo]
                if not preparadas:
                    return []
                if self._conn.in_transaction:
                    # revisión X9 (TMG-04/SAF-07): una transacción que otro
                    # método dejó abierta tras una excepción no se mezcla con
                    # el lote (su commit confirmaría trabajo ajeno)
                    logger.warning("audit_log: transacción previa abierta; se deshace antes del lote")
                    self._conn.rollback()
                self._conn.execute("BEGIN IMMEDIATE")
                for fila in preparadas:
                    ids.append(self._conn.execute(_SQL_AUDITORIA, fila).lastrowid)
                self._conn.commit()
            except BaseException:
                try:
                    if self._conn.in_transaction:
                        self._conn.rollback()
                except Exception:
                    logger.exception("audit_log: no se pudo deshacer el lote")
                raise
        return ids

    def registrar_auditoria_tras_cierre(self, evento: str, entidad: str = "",
                                        detalle: dict | None = None) -> None:
        """D8-3.21 (tanda 8): una fila de audit_log después de close() (la
        secuencia de apagado ya cerró la base cuando Windows rechaza el
        apagado). Abre y cierra su propia conexión, sin tomar `self._lock`
        (SAF-05/TMG-03 de la revisión final: un cierre colgado con el lock no
        la bloquea; SQLite serializa las dos conexiones) y sin crear el
        archivo si no existe (`mode=rw`)."""
        motivo = self._motivo_no_registrar(evento)
        if motivo:
            _al_log_de_desarrollo(evento, motivo, "", entidad, detalle)
            return
        uri = Path(self._path).resolve().as_uri() + "?mode=rw"
        con = sqlite3.connect(uri, uri=True, timeout=10.0)
        try:
            con.execute(
                _SQL_AUDITORIA,
                (datetime.now().isoformat(timespec="seconds"), "", "", evento,
                 entidad or "", None, None,
                 json.dumps(detalle, ensure_ascii=False) if detalle else None),
            )
            con.commit()
        finally:
            con.close()

    # ------------------------------------------------------------------
    # Modo fábrica (DF-01, DF-02): tabla estado_fabrica
    # ------------------------------------------------------------------

    def base_usada(self) -> bool:
        """Composición de módulos (SAF-01 de la revisión): True si la base
        tiene ciclos o una fila `equipo_instalado` (equipo ya instalado). Ante
        cualquier error, True (falla segura: no se compacta). Nunca lanza."""
        try:
            with self._lock:
                return bool(self._conn.execute(_SQL_BASE_USADA).fetchone()[0])
        except Exception:
            logger.exception("No se pudo saber si la base ya se usó: se toma como usada")
            return True

    def estado_fabrica(self) -> str:
        """'FABRICA' o 'ENTREGADO'. Sin fila, con un valor desconocido o ante
        cualquier error, 'ENTREGADO' (la dirección segura frente a FAB-01).
        Nunca lanza."""
        try:
            with self._lock:
                fila = self._conn.execute(
                    "SELECT estado FROM estado_fabrica WHERE id = 1").fetchone()
        except Exception:
            logger.exception("No se pudo leer estado_fabrica: se toma ENTREGADO")
            return ESTADO_ENTREGADO
        if fila is not None and fila[0] == ESTADO_FABRICA:
            return ESTADO_FABRICA
        return ESTADO_ENTREGADO

    def entrar_modo_fabrica_e_instalar(self, *, primera_instalacion: bool, entidad: str = "",
                                       detalle: dict | None = None,
                                       usuario: str = "sistema") -> str:
        """DF-02: la fila `equipo_instalado` del final del asistente y, si se
        cumplen las tres condiciones, la entrada a FÁBRICA en la MISMA
        transacción: (1) código de primera instalación (`primera_instalacion`),
        (2) estado_fabrica sin fila y (3) base sin ciclos ni `equipo_instalado`
        anterior. Si una condición no se cumple, solo escribe `equipo_instalado`
        (como antes) y el estado no cambia. Si la transacción falla, se deshace
        y se escribe solo `equipo_instalado` (sin fila = ENTREGADO, la dirección
        segura); un error de esa segunda escritura se relanza.

        Respeta el filtro de la bitácora (`_motivo_no_registrar`): si
        `equipo_instalado` no se registra (instalación suprimida), tampoco se
        entra a FÁBRICA. Devuelve el estado resultante."""
        motivo = self._motivo_no_registrar(EVENTO_EQUIPO_INSTALADO)
        if motivo:
            _al_log_de_desarrollo(EVENTO_EQUIPO_INSTALADO, motivo, usuario, entidad, detalle)
            logger.warning("Modo fábrica: equipo_instalado no se registra (%s); "
                           "el estado no cambia", motivo)
            return self.estado_fabrica()
        fila = _fila_auditoria(EVENTO_EQUIPO_INSTALADO, usuario, "", entidad, None, None, detalle)
        entro = False
        try:
            with self._lock:
                try:
                    if self._conn.in_transaction:
                        logger.warning("Modo fábrica: transacción previa abierta; se deshace")
                        self._conn.rollback()
                    self._conn.execute("BEGIN IMMEDIATE")
                    hay_fila = self._conn.execute(
                        "SELECT EXISTS (SELECT 1 FROM estado_fabrica)").fetchone()[0]
                    usada = self._conn.execute(_SQL_BASE_USADA).fetchone()[0]
                    if primera_instalacion is True and not hay_fila and not usada:
                        # antes que equipo_instalado: el trigger solo_base_nueva
                        # rechazaría FÁBRICA con esa fila ya escrita
                        self._conn.execute(
                            "INSERT INTO estado_fabrica (id, estado, creado) VALUES (1, ?, ?)",
                            (ESTADO_FABRICA, datetime.now().isoformat(timespec="seconds")))
                        entro = True
                    else:
                        logger.info("Modo fábrica: no se entra (primera=%s, fila=%s, base usada=%s)",
                                    primera_instalacion is True, bool(hay_fila), bool(usada))
                    self._conn.execute(_SQL_AUDITORIA, fila)
                    self._conn.commit()
                except BaseException:
                    entro = False
                    try:
                        if self._conn.in_transaction:
                            self._conn.rollback()
                    except Exception:
                        logger.exception("Modo fábrica: no se pudo deshacer la transacción")
                    raise
        except Exception:
            logger.exception("Modo fábrica: falló la entrada; se registra solo equipo_instalado "
                             "y el equipo queda en ENTREGADO")
            self.registrar_auditoria(EVENTO_EQUIPO_INSTALADO, usuario=usuario, entidad=entidad,
                                     detalle=detalle)
            return self.estado_fabrica()
        if entro:
            logger.warning("Modo fábrica: el equipo entra en FÁBRICA (serie %s)", entidad)
        return ESTADO_FABRICA if entro else self.estado_fabrica()

    # ── Cierre de fabricación (Etapa 5, DF-05) ─────────────────────────
    _TABLAS_CONTEO_CIERRE = ("ciclos", "lecturas", "alarmas_historial", "audit_log",
                             "mantenimientos", "operadores", "catalogo_carga", "ciclo_carga")

    def conteos_cierre_fabrica(self) -> dict:
        """Filas que el cierre de fabricación deja fuera de la base nueva, por
        tabla, más `usuarios_prueba` (cuentas que no son del sistema). Solo
        lectura. Lanza si la base no responde."""
        with self._lock:
            salida = {t: int(self._conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0])
                      for t in self._TABLAS_CONTEO_CIERRE}
            salida["usuarios_prueba"] = int(self._conn.execute(
                "SELECT COUNT(*) FROM usuarios WHERE COALESCE(cuenta_sistema, 0) = 0"
            ).fetchone()[0])
        return salida

    def datos_para_cierre_fabrica(self) -> tuple[list[dict], dict | None]:
        """Lo que pasa de esta base a la nueva en el cierre: las filas crudas
        de `system_params` y la PRIMERA fila `equipo_instalado` de la bitácora
        (PA-08: la instalación original; None si no la hay). Solo lectura."""
        with self._lock:
            parametros = [dict(f) for f in self._conn.execute(
                "SELECT clave, valor, defecto, minimo, maximo FROM system_params ORDER BY clave")]
            fila = self._conn.execute(
                "SELECT ts, usuario, rol, evento, entidad, valor_anterior, valor_nuevo, detalle "
                "FROM audit_log WHERE evento = ? ORDER BY id LIMIT 1",
                (EVENTO_EQUIPO_INSTALADO,)).fetchone()
        return parametros, (dict(fila) if fila is not None else None)

    def preparar_base_entregada(self, *, parametros: list[dict], equipo_instalado: dict | None,
                                usuario: str, rol: str, detalle_liberacion: dict,
                                fecha_liberacion: str, hash_paquete: str) -> None:
        """Siembra de la base NUEVA del cierre de fabricación (FAB-07, D-11,
        D-12, PA-08), en UNA transacción: `system_params` vigentes (el valor
        vigente pasa a ser también el defecto, sin usuario ni fecha: es la base
        de fábrica del equipo), `estado_fabrica` ENTREGADO con la fecha y el
        hash del paquete, la fila `equipo_instalado` original (mismos campos y
        fecha) y una sola fila `equipo_liberado_fabrica`. Solo sobre una base
        recién creada: con ciclos, bitácora o estado ya escritos lanza
        RuntimeError sin tocar nada. Nunca borra filas ni toca triggers."""
        with self._lock:
            usada = self._conn.execute(
                "SELECT EXISTS (SELECT 1 FROM ciclos) OR EXISTS (SELECT 1 FROM audit_log)"
                " OR EXISTS (SELECT 1 FROM estado_fabrica)").fetchone()[0]
            if usada:
                raise RuntimeError("la base del cierre no está vacía")
            try:
                if self._conn.in_transaction:
                    self._conn.rollback()
                self._conn.execute("BEGIN IMMEDIATE")
                for p in parametros:
                    self._conn.execute(
                        "INSERT INTO system_params (clave, valor, defecto, minimo, maximo,"
                        " usuario, fecha) VALUES (?,?,?,?,?,'',NULL)",
                        (p["clave"], p["valor"], p["valor"], p.get("minimo"), p.get("maximo")))
                self._conn.execute(
                    "INSERT INTO estado_fabrica (id, estado, fecha_liberacion, hash_paquete, creado)"
                    " VALUES (1, ?, ?, ?, ?)",
                    (ESTADO_ENTREGADO, fecha_liberacion, hash_paquete, fecha_liberacion))
                if equipo_instalado is not None:
                    e = equipo_instalado
                    self._conn.execute(_SQL_AUDITORIA, (
                        e.get("ts"), e.get("usuario") or "", e.get("rol") or "",
                        EVENTO_EQUIPO_INSTALADO, e.get("entidad") or "", e.get("valor_anterior"),
                        e.get("valor_nuevo"), e.get("detalle")))
                fila = list(_fila_auditoria(EVENTO_EQUIPO_LIBERADO, usuario, rol, "",
                                            None, None, detalle_liberacion))
                fila[0] = fecha_liberacion
                self._conn.execute(_SQL_AUDITORIA, tuple(fila))
                self._conn.commit()
            except BaseException:
                if self._conn.in_transaction:
                    self._conn.rollback()
                raise

    # ------------------------------------------------------------------
    # Parámetros del equipo (O2a, tanda 6): tabla system_params
    # ------------------------------------------------------------------

    def listar_parametros_sistema(self) -> dict[str, dict]:
        """{clave: fila} con `valor` y `defecto` ya decodificados del JSON."""
        with self._lock:
            filas = self._conn.execute("SELECT * FROM system_params").fetchall()
        resultado = {}
        for f in filas:
            d = dict(f)
            try:
                d["valor"] = json.loads(d["valor"])
                d["defecto"] = json.loads(d["defecto"]) if d["defecto"] is not None else None
            except (TypeError, ValueError):
                continue                       # fila ilegible: se ignora (vale la de fábrica)
            resultado[d["clave"]] = d
        return resultado

    def guardar_parametro_sistema(self, clave: str, valor, defecto, minimo, maximo,
                                  usuario: str = "", fecha: str | None = None) -> None:
        """Inserta o reemplaza la fila. `fecha` None conserva NULL (sembrado
        de fábrica, sin cambio de usuario)."""
        with self._lock:
            self._conn.execute(
                "INSERT INTO system_params (clave, valor, defecto, minimo, maximo, usuario, fecha)"
                " VALUES (?,?,?,?,?,?,?) ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor,"
                " defecto=excluded.defecto, minimo=excluded.minimo, maximo=excluded.maximo,"
                " usuario=excluded.usuario, fecha=excluded.fecha",
                (clave, json.dumps(valor), json.dumps(defecto), minimo, maximo,
                 usuario or "", fecha))
            self._conn.commit()

    # ------------------------------------------------------------------
    # Mantenimientos realizados (M1, tanda 3)
    # ------------------------------------------------------------------

    def registrar_mantenimiento(self, fecha: str, usuario: str, tipo: str,
                                observaciones: str, ciclos: int | None) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO mantenimientos (fecha, usuario, tipo, observaciones, ciclos)"
                " VALUES (?,?,?,?,?)", (fecha, usuario or "", tipo or "", observaciones or "", ciclos))
            self._conn.commit()
            return cur.lastrowid

    def ultimo_mantenimiento(self, tipo: str | None = "preventivo") -> dict | None:
        """El más reciente del `tipo` dado por fecha (y por id si coinciden).
        Por defecto solo el preventivo: es el único que reinicia el contador
        (MNT-01, D-2 de planeacion_mantenimiento.md). `tipo=None` = cualquiera."""
        if tipo is None:
            return self.ultimo_registro()
        with self._lock:
            fila = self._conn.execute(
                "SELECT * FROM mantenimientos WHERE tipo = ? ORDER BY fecha DESC, id DESC LIMIT 1",
                (tipo,)).fetchone()
        return dict(fila) if fila else None

    def ultimo_registro(self) -> dict | None:
        """El registro de mantenimiento más reciente de CUALQUIER tipo (fecha,
        luego id). Lo usa la protección del reloj (MNT-01)."""
        with self._lock:
            fila = self._conn.execute(
                "SELECT * FROM mantenimientos ORDER BY fecha DESC, id DESC LIMIT 1").fetchone()
        return dict(fila) if fila else None

    def listar_mantenimientos(self, limite: int = 50) -> list[dict]:
        with self._lock:
            filas = self._conn.execute(
                "SELECT * FROM mantenimientos ORDER BY fecha DESC, id DESC LIMIT ?",
                (int(limite),)).fetchall()
        return [dict(f) for f in filas]

    def conteo_ciclos_por_programa(self) -> dict[int, int]:
        """{numero de programa: ciclos terminados} desde el historial (B6, tanda 4).
        Cuenta todo ciclo cerrado (completo, abortado o con fallo); un ciclo aún en
        curso (sin resultado) o anterior a la columna `numero_programa` no cuenta."""
        with self._lock:
            filas = self._conn.execute(
                "SELECT numero_programa, COUNT(*) FROM ciclos"
                " WHERE numero_programa IS NOT NULL AND resultado IS NOT NULL"
                " GROUP BY numero_programa").fetchall()
        return {int(f[0]): int(f[1]) for f in filas}

    def get_auditoria(self, evento: str | None = None, entidad: str | None = None,
                      limite: int = 100) -> list[dict]:
        """Filas de audit_log, la más reciente primero, con `detalle` ya decodificado."""
        condiciones, params = [], []
        if evento is not None:
            condiciones.append("evento = ?")
            params.append(evento)
        if entidad is not None:
            condiciones.append("entidad = ?")
            params.append(entidad)
        where = ("WHERE " + " AND ".join(condiciones)) if condiciones else ""
        params.append(limite)
        with self._lock:
            filas = self._conn.execute(
                f"SELECT * FROM audit_log {where} ORDER BY id DESC LIMIT ?", params
            ).fetchall()
        resultado = []
        for f in filas:
            d = dict(f)
            d["detalle"] = json.loads(d["detalle"]) if d["detalle"] else None
            resultado.append(d)
        return resultado

    def consultar_auditoria(self, desde: str | None = None, hasta: str | None = None,
                            usuario: str | None = None, evento: str | None = None,
                            limite: int = 20, desplazamiento: int = 0,
                            eventos: list[str] | None = None) -> tuple[list[dict], int]:
        """O2e: página de audit_log (la más reciente primero) y total con los
        mismos filtros. `desde`/`hasta` comparan contra `ts` (ISO local).
        BIT-04 (tanda 17): las filas de eventos retirados no se muestran.
        BIT-05: `eventos` (lista, p. ej. los de una categoría) filtra con IN;
        una lista vacía no da filas."""
        retirados = sorted(bitacora.EVENTOS_RETIRADOS)
        condiciones = [f"evento NOT IN ({','.join('?' * len(retirados))})"]
        params: list = list(retirados)
        for cond, valor in (("ts >= ?", desde), ("ts < ?", hasta), ("usuario = ?", usuario),
                            ("evento = ?", evento)):
            if valor:
                condiciones.append(cond)
                params.append(valor)
        if eventos is not None:
            condiciones.append(f"evento IN ({','.join('?' * len(eventos))})" if eventos else "0")
            params.extend(eventos)
        where = ("WHERE " + " AND ".join(condiciones)) if condiciones else ""
        with self._lock:
            total = self._conn.execute(f"SELECT COUNT(*) FROM audit_log {where}", params).fetchone()[0]
            filas = self._conn.execute(
                f"SELECT * FROM audit_log {where} ORDER BY id DESC LIMIT ? OFFSET ?",
                [*params, int(limite), int(desplazamiento)]).fetchall()
        resultado = []
        for f in filas:
            d = dict(f)
            try:
                d["detalle"] = json.loads(d["detalle"]) if d["detalle"] else None
            except (TypeError, ValueError):
                pass
            resultado.append(d)
        return resultado, int(total)

    def valores_auditoria(self) -> tuple[list[str], list[str]]:
        """Usuarios y eventos distintos de audit_log (para los filtros)."""
        with self._lock:
            retirados = sorted(bitacora.EVENTOS_RETIRADOS)
            no_retirado = f"evento NOT IN ({','.join('?' * len(retirados))})"
            usuarios = [r[0] for r in self._conn.execute(
                "SELECT DISTINCT usuario FROM audit_log WHERE usuario <> '' AND "
                f"{no_retirado} ORDER BY usuario", retirados)]
            eventos = [r[0] for r in self._conn.execute(
                f"SELECT DISTINCT evento FROM audit_log WHERE {no_retirado} ORDER BY evento",
                retirados)]
        return usuarios, eventos

    def _motivo_no_registrar(self, evento: str) -> str | None:
        """BIT-02/04 (tanda 17): None si la fila va a audit_log; si no, el motivo
        (para el log de desarrollo). Filtro central: no se toca cada llamada."""
        if not bitacora.se_registra(evento):
            return "evento retirado"
        consulta = self.instalacion_en_curso
        if consulta is not None:
            try:
                if consulta() is True:
                    logger.warning("audit_log: instalación no terminada; %s no se registra", evento)
                    return "instalación en curso"
            except Exception:
                logger.exception("audit_log: no se pudo saber si la instalación terminó; se registra")
        if evento not in bitacora.EVENTOS_REGISTRADOS:
            logger.warning("audit_log: evento sin clasificar en bitacora.py: %s (se registra)", evento)
        return None

    # ------------------------------------------------------------------
    # Ciclos
    # ------------------------------------------------------------------

    def max_numero_ciclo(self, espera_s: float | None = None) -> int:
        """MAX(numero_ciclo). Con `espera_s` (TMG-02: llamada desde el tick)
        no espera el candado de la base más de ese tiempo: lanza TimeoutError
        y quien llama sigue sin el dato."""
        if espera_s is None:
            self._lock.acquire()
        elif not self._lock.acquire(timeout=espera_s):
            raise TimeoutError("base ocupada")
        try:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(numero_ciclo), 0) FROM ciclos").fetchone()
        finally:
            self._lock.release()
        return row[0]

    def indice_numero_unico(self) -> bool:
        """True si existe el índice UNIQUE de v3 (no se crea con duplicados)."""
        with self._lock:
            return self._conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='index' AND name='idx_ciclos_numero_unico'"
            ).fetchone() is not None

    def cerrar_ciclos_interrumpidos(self, motivo: str) -> list[dict]:
        """D-08 / PF-17: todo ciclo sin fecha_fin quedó interrumpido (corte de
        energía o reinicio). Se cierra como INTERRUMPIDO, nunca se reanuda.
        ENT-07 (tanda 31): uno con resultado (`fecha_resultado`) y sin entrega
        de la cámara conserva su resultado y recibe la fecha de fin del
        arranque y el aviso de entrega no registrada. Devuelve todas las filas
        cerradas (la más reciente al final): las dos clases cuentan como ciclo
        interrumpido (DECISIÓN SIN CONFIRMAR)."""
        ahora = datetime.now().isoformat()
        with self._lock:
            filas = [dict(f) for f in self._conn.execute(
                "SELECT * FROM ciclos WHERE fecha_fin IS NULL ORDER BY id").fetchall()]
            if filas:
                for fila in filas:
                    if fila.get("fecha_resultado"):
                        self._conn.execute(
                            "UPDATE ciclos SET fecha_fin=?, avisos_ticket=? "
                            "WHERE id=? AND fecha_fin IS NULL",
                            (ahora, _avisos_con_corte(fila.get("avisos_ticket")), fila["id"]))
                    else:
                        self._conn.execute(
                            "UPDATE ciclos SET fecha_fin=?, resultado='INTERRUMPIDO', "
                            "motivo_fallo=? WHERE id=? AND fecha_fin IS NULL",
                            (ahora, motivo, fila["id"]))
                self._conn.commit()
        return filas

    def siguiente_numero_ciclo(self) -> int:
        """Retorna MAX(numero_ciclo)+1 ó 1 si la tabla está vacía."""
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(numero_ciclo), 0) FROM ciclos"
            ).fetchone()
        return row[0] + 1

    def crear_ciclo(
        self,
        numero: int,
        tipo: str,
        nombre: str,
        temp_ester,
        tiempo_ester,
        modelo: str,
        serie: str,
        version_sw: str,
        operador: str = "",
        asignacion_sensores: str = "",
        numero_programa: int | None = None,
        uuid: str | None = None,
        programa_json: str | None = None,
        serie_original: str | None = None,
        modelo_original: str | None = None,
        carga: dict | None = None,
        columnas_ticket: list | None = None,
    ) -> int:
        """Inserta un nuevo ciclo y retorna su ID. `serie_original` y
        `modelo_original` solo los trae un equipo instalado por automatización
        (NULL en fabricación). RCB-04.3: `carga` ({"lote", "elementos",
        "impresion"}, ya resuelta) se escribe en la misma transacción que la
        fila del ciclo (lote, modo de impresión y una fila por código)."""
        with self._lock:
          try:
            cur = self._conn.execute(
                """
                INSERT INTO ciclos
                    (numero_ciclo, fecha_inicio, tipo_ciclo, nombre_ciclo,
                     temp_esterilizacion, tiempo_esterilizacion,
                     modelo, serie, version_sw, operador,
                     asignacion_sensores, numero_programa, uuid, programa_json,
                     serie_original, modelo_original)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    numero,
                    datetime.now().isoformat(),
                    tipo or "",
                    nombre or "",
                    temp_ester,
                    tiempo_ester,
                    modelo or "",
                    serie or "",
                    version_sw or "",
                    operador or "",
                    asignacion_sensores or "",
                    numero_programa,
                    uuid,
                    programa_json,
                    serie_original,
                    modelo_original,
                ),
            )
            self._insertar_columnas_ticket(cur.lastrowid, columnas_ticket)   # TIR-07
            self._insertar_carga(cur.lastrowid, carga)
            self._conn.commit()
            return cur.lastrowid
          except Exception:
            self._conn.rollback()
            raise

    def _insertar_columnas_ticket(self, ciclo_id: int, columnas) -> None:
        """Con _lock tomado y dentro de la transacción del ciclo (TIR-07). Sin
        columnas válidas no escribe nada: el ciclo queda como uno anterior a
        TIR (Principal y presión de cámara)."""
        texto = _columnas_ticket_json(columnas) if columnas is not None else None
        if texto is not None:
            self._conn.execute("UPDATE ciclos SET columnas_ticket=? WHERE id=?", (texto, ciclo_id))

    def _insertar_carga(self, ciclo_id: int, carga: dict | None) -> None:
        """Con _lock tomado y dentro de la transacción del ciclo (RCB-05)."""
        if not isinstance(carga, dict) or not carga.get("lote"):
            return
        lote, impresion = _lote_e_impresion(carga)
        self._conn.execute("UPDATE ciclos SET lote_carga=?, impresion_carga=? WHERE id=?",
                           (lote, impresion, ciclo_id))
        for orden, e in enumerate(carga.get("elementos") or []):
            self._conn.execute(
                "INSERT INTO ciclo_carga (ciclo_id, codigo, nombre, en_catalogo, cantidad, "
                "manual, orden) VALUES (?,?,?,?,?,?,?)",
                (ciclo_id, str(e["codigo"]), e.get("nombre"), 1 if e.get("en_catalogo") else 0,
                 int(e["cantidad"]), 1 if e.get("manual") else 0, orden))

    def buscar_ciclos_por_carga(self, texto: str, limite: int = 500) -> list:
        """RCB-07.3: ciclos cuyo lote es `texto` o que tienen ese código en su
        carga; coincidencia exacta sin distinguir mayúsculas, más recientes
        primero."""
        with self._lock:
            return self._conn.execute(
                "SELECT * FROM ciclos WHERE lote_carga = ? COLLATE NOCASE OR id IN ("
                " SELECT ciclo_id FROM ciclo_carga WHERE codigo = ? COLLATE NOCASE) "
                "ORDER BY fecha_inicio DESC, id DESC LIMIT ?",
                (texto, texto, int(limite))).fetchall()

    def get_carga_ciclo(self, ciclo_id: int) -> dict | None:
        """RCB-07: carga de un ciclo ({"lote", "impresion", "elementos"}) o
        None si el ciclo no tiene carga."""
        with self._lock:
            fila = self._conn.execute("SELECT lote_carga, impresion_carga FROM ciclos WHERE id=?",
                                      (ciclo_id,)).fetchone()
            if fila is None or not fila["lote_carga"]:
                return None
            elementos = self._conn.execute(
                "SELECT codigo, nombre, en_catalogo, cantidad, manual FROM ciclo_carga "
                "WHERE ciclo_id=? ORDER BY orden, id", (ciclo_id,)).fetchall()
        return {"lote": fila["lote_carga"], "impresion": fila["impresion_carga"],
                "elementos": [{"codigo": e["codigo"], "nombre": e["nombre"],
                               "en_catalogo": bool(e["en_catalogo"]),
                               "cantidad": e["cantidad"], "manual": bool(e["manual"])}
                              for e in elementos]}

    def _fijar_f0_exposicion(self, ciclo_id: int, f0_exposicion: float | None) -> None:
        """F0E-03: escribe el F0 de exposición solo si hay valor (llamar con el
        lock tomado). Sin valor no toca la columna: un cierre posterior sin F0
        no borra el que guardó el resultado."""
        if f0_exposicion is not None:
            self._conn.execute("UPDATE ciclos SET f0_exposicion=? WHERE id=?",
                               (f0_exposicion, ciclo_id))

    def cerrar_ciclo(self, ciclo_id: int, resultado: str, motivo_fallo: str | None = None,
                     codigo_fallo: str | None = None, f0_final: float | None = None,
                     valores_fallo: dict | None = None, avisos_ticket: dict | None = None,
                     fecha_fin: str | None = None, f0_exposicion: float | None = None):
        """Registra la hora de fin, el resultado y (si lo hay) el motivo, el
        código y los parámetros del fallo, y el F0 final si el ciclo tenía F0 activo.
        `avisos_ticket` (D8-2.14): líneas de aviso del pie del ticket.
        ENT-07 (tanda 31): la hora de fin es la de la entrega de la cámara o la
        confirmación; el resultado ya se guardó con `registrar_resultado` y
        `fecha_resultado` no cambia aquí."""
        with self._lock:
            self._conn.execute(
                "UPDATE ciclos SET fecha_fin=?, resultado=?, motivo_fallo=?, codigo_fallo=?, "
                "f0_final=?, valores_fallo=?, avisos_ticket=? WHERE id=?",
                (fecha_fin or datetime.now().isoformat(), resultado, motivo_fallo or "",
                 codigo_fallo or "", f0_final, _valores_fallo_json(valores_fallo),
                 _valores_fallo_json(avisos_ticket), ciclo_id),
            )
            self._fijar_f0_exposicion(ciclo_id, f0_exposicion)
            self._conn.commit()

    def registrar_resultado(self, ciclo_id: int, resultado: str,
                            motivo_fallo: str | None = None, codigo_fallo: str | None = None,
                            f0_final: float | None = None, valores_fallo: dict | None = None,
                            avisos_ticket: dict | None = None,
                            fecha_resultado: str | None = None,
                            f0_exposicion: float | None = None) -> None:
        """ENT-07 (tanda 31): resultado del ciclo en su instante (fallo,
        cancelación o COMPLETADO), sin `fecha_fin`: el ciclo sigue abierto
        hasta la entrega de la cámara o la confirmación (`cerrar_ciclo`)."""
        with self._lock:
            self._conn.execute(
                "UPDATE ciclos SET fecha_resultado=?, resultado=?, motivo_fallo=?, "
                "codigo_fallo=?, f0_final=?, valores_fallo=?, avisos_ticket=? "
                "WHERE id=?",
                (fecha_resultado or datetime.now().isoformat(), resultado, motivo_fallo or "",
                 codigo_fallo or "", f0_final, _valores_fallo_json(valores_fallo),
                 _valores_fallo_json(avisos_ticket), ciclo_id),
            )
            self._fijar_f0_exposicion(ciclo_id, f0_exposicion)
            self._conn.commit()

    def actualizar_avisos_ticket(self, ciclo_id: int, avisos_ticket: dict | None) -> None:
        """A13 (tanda 28): reescribe las líneas de aviso del pie de un ciclo ya
        cerrado (el secado tras fallo se conoce después del cierre)."""
        with self._lock:
            self._conn.execute("UPDATE ciclos SET avisos_ticket=? WHERE id=?",
                               (_valores_fallo_json(avisos_ticket), ciclo_id))
            self._conn.commit()

    def importar_ciclo_respaldo(self, encabezado: dict, lecturas: list[dict],
                                cierre: dict | None, motivo_interrumpido: str,
                                resultado: dict | None = None) -> bool:
        """Reimporta un ciclo del respaldo JSONL (T8, §7.4) en una sola
        transacción. Idempotente por uuid. Devuelve "importado" (no estaba),
        "completado" (estaba incompleto: la base falló a mitad de ciclo; se
        agregan las lecturas que faltan y, si no tenía fin, el cierre del
        respaldo; SAF-02) o "ya_registrado". Sin cierre, un ciclo nuevo queda
        INTERRUMPIDO. ENT-07 (tanda 31): sin cierre pero con el registro
        `resultado` (corte durante la espera de la entrega), conserva su
        resultado, fecha de fin = importación y aviso de entrega no registrada."""
        uuid_ciclo = encabezado.get("uuid")
        if not uuid_ciclo:
            raise ValueError("respaldo sin uuid")
        carga = _carga_de_respaldo(encabezado.get("carga"))
        with self._lock:
            fila = self._conn.execute("SELECT id, fecha_fin FROM ciclos WHERE uuid=?",
                                      (uuid_ciclo,)).fetchone()
            if fila is not None:
                return self._completar_ciclo_respaldo(fila["id"], fila["fecha_fin"],
                                                      lecturas, cierre, resultado)
            fecha_resultado = (resultado.get("fecha_resultado") or None
                               if isinstance(resultado, dict) else None)
            try:
                if cierre is not None:
                    fin = (cierre.get("fecha_fin") or datetime.now().isoformat(),
                           cierre.get("resultado") or "DESCONOCIDO",
                           cierre.get("motivo") or "", cierre.get("codigo") or "",
                           cierre.get("f0_final"),
                           _valores_fallo_json(cierre.get("avisos_ticket")))
                elif isinstance(resultado, dict):
                    fecha_resultado = fecha_resultado or datetime.now().isoformat()
                    fin = (datetime.now().isoformat(),
                           resultado.get("resultado") or "DESCONOCIDO",
                           resultado.get("motivo") or "", resultado.get("codigo") or "",
                           resultado.get("f0_final"),
                           _avisos_con_corte(_valores_fallo_json(resultado.get("avisos_ticket"))))
                else:
                    fin = (datetime.now().isoformat(), "INTERRUMPIDO",
                           motivo_interrumpido, "", None, "")
                cur = self._conn.execute(
                    """
                    INSERT INTO ciclos
                        (numero_ciclo, fecha_inicio, tipo_ciclo, nombre_ciclo,
                         temp_esterilizacion, tiempo_esterilizacion,
                         modelo, serie, version_sw, operador,
                         asignacion_sensores, numero_programa, uuid, programa_json,
                         fecha_fin, resultado, motivo_fallo, codigo_fallo, f0_final,
                         avisos_ticket, serie_original, modelo_original, fecha_resultado)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        encabezado.get("numero"),
                        encabezado.get("fecha_inicio") or datetime.now().isoformat(),
                        encabezado.get("tipo") or "",
                        encabezado.get("nombre") or "",
                        encabezado.get("temp_ester"),
                        encabezado.get("tiempo_ester"),
                        encabezado.get("modelo") or "",
                        encabezado.get("serie") or "",
                        encabezado.get("version_sw") or "",
                        encabezado.get("operador") or "",
                        encabezado.get("asignacion_sensores") or "",
                        encabezado.get("numero_programa"),
                        uuid_ciclo,
                        encabezado.get("programa_json"),
                    ) + fin + (
                        encabezado.get("serie_original"),
                        encabezado.get("modelo_original"),
                        fecha_resultado,
                    ),
                )
                ciclo_id = cur.lastrowid
                # F0E-03: F0 de exposición del cierre o del resultado
                fuente_f0 = cierre if cierre is not None else resultado
                if isinstance(fuente_f0, dict):
                    self._conn.execute("UPDATE ciclos SET f0_exposicion=? WHERE id=?",
                                       (_f0_respaldo(fuente_f0.get("f0_exposicion")), ciclo_id))
                self._insertar_columnas_ticket(ciclo_id, encabezado.get("columnas_ticket"))
                self._insertar_carga(ciclo_id, carga)   # RCB-04.4
                for l in lecturas:
                    self._insertar_lectura_respaldo(ciclo_id, l)
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return "importado"

    def _insertar_lectura_respaldo(self, ciclo_id: int, l: dict) -> None:
        temp, pres, tp = l.get("temp"), l.get("pres"), l.get("temp_principal")
        self._conn.execute(
            """
            INSERT INTO lecturas
                (ciclo_id, timestamp_rel, timestamp_abs, fase_codigo,
                 temp_camara, pres_camara, para_imprimir, temp_principal,
                 valor_1, valor_2, valor_3)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """,
            (ciclo_id, l.get("timestamp_rel") or "", l.get("timestamp_abs") or "",
             l.get("fase_codigo") or "",
             round(temp, 2) if isinstance(temp, (int, float)) else None,
             round(pres, 2) if isinstance(pres, (int, float)) else None,
             1 if l.get("para_imprimir") else 0,
             round(tp, 2) if isinstance(tp, (int, float)) else None,
             # TIR-07: un respaldo viejo no trae los valores (NULL)
             _redondear(l.get("valor_1")), _redondear(l.get("valor_2")),
             _redondear(l.get("valor_3"))),
        )

    def _completar_ciclo_respaldo(self, ciclo_id: int, fecha_fin, lecturas: list[dict],
                                  cierre: dict | None, resultado: dict | None = None) -> str:
        """Con _lock tomado. SAF-02 de T8: agrega las lecturas del respaldo que
        faltan (clave: timestamp_abs, timestamp_rel y fase) y, si la fila no
        tiene fin, aplica el cierre del respaldo. Una fila ya cerrada conserva
        su resultado. ENT-07 (tanda 31): sin cierre y con el registro
        `resultado`, aplica el resultado y el aviso de entrega no registrada
        SIN fijar la fecha de fin (M1 de la revisión): la fila la cierra
        `cerrar_ciclos_interrumpidos`, que la audita como ciclo interrumpido y
        la deja como el ciclo interrumpido del arranque."""
        if not isinstance(resultado, dict):
            resultado = None
        existentes = {
            (r["timestamp_abs"], r["timestamp_rel"], r["fase_codigo"])
            for r in self._conn.execute(
                "SELECT timestamp_abs, timestamp_rel, fase_codigo FROM lecturas WHERE ciclo_id=?",
                (ciclo_id,)).fetchall()
        }
        faltan = [l for l in lecturas
                  if (l.get("timestamp_abs") or "", l.get("timestamp_rel") or "",
                      l.get("fase_codigo") or "") not in existentes]
        cerrar = fecha_fin is None and cierre is not None
        con_resultado = fecha_fin is None and cierre is None and resultado is not None
        if not faltan and not cerrar and not con_resultado:
            return "ya_registrado"
        try:
            for l in faltan:
                self._insertar_lectura_respaldo(ciclo_id, l)
            if cerrar and resultado is not None and resultado.get("fecha_resultado"):
                self._conn.execute(
                    "UPDATE ciclos SET fecha_resultado=? WHERE id=? AND fecha_resultado IS NULL",
                    (resultado["fecha_resultado"], ciclo_id))
            if con_resultado:
                self._conn.execute(
                    "UPDATE ciclos SET resultado=?, motivo_fallo=?, codigo_fallo=?, "
                    "f0_final=?, f0_exposicion=?, valores_fallo=?, avisos_ticket=?, "
                    "fecha_resultado=COALESCE(fecha_resultado, ?) WHERE id=?",
                    (resultado.get("resultado") or "DESCONOCIDO", resultado.get("motivo") or "",
                     resultado.get("codigo") or "", resultado.get("f0_final"),
                     _f0_respaldo(resultado.get("f0_exposicion")),
                     _valores_fallo_json(resultado.get("valores")),
                     _avisos_con_corte(_valores_fallo_json(resultado.get("avisos_ticket"))),
                     resultado.get("fecha_resultado") or datetime.now().isoformat(), ciclo_id))
            if cerrar:
                self._conn.execute(
                    "UPDATE ciclos SET fecha_fin=?, resultado=?, motivo_fallo=?, codigo_fallo=?, "
                    "f0_final=?, f0_exposicion=?, valores_fallo=?, avisos_ticket=? WHERE id=?",
                    (cierre.get("fecha_fin") or datetime.now().isoformat(),
                     cierre.get("resultado") or "DESCONOCIDO", cierre.get("motivo") or "",
                     cierre.get("codigo") or "", cierre.get("f0_final"),
                     _f0_respaldo(cierre.get("f0_exposicion")),
                     _valores_fallo_json(cierre.get("valores")),
                     _valores_fallo_json(cierre.get("avisos_ticket")), ciclo_id))
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        return "completado"

    def get_ciclo(self, ciclo_id: int):
        with self._lock:
            return self._conn.execute(
                "SELECT * FROM ciclos WHERE id=?", (ciclo_id,)
            ).fetchone()

    def get_ciclos_recientes(self, limite: int = 50) -> list:
        with self._lock:
            return self._conn.execute(
                "SELECT * FROM ciclos ORDER BY id DESC LIMIT ?", (limite,)
            ).fetchall()

    def get_resumen_ciclos(self, desde: str) -> dict:
        """Resumen de solo lectura para el Menú Principal (GET /cycle/summary).

        total: último numero_ciclo (no un conteo de filas: sobrevive a filas
               faltantes, pero no a vaciar la tabla — TODO(MP-06a)).
        hoy:   ciclos terminados (con fecha_fin, cualquier resultado) desde
               `desde`, medianoche local en el mismo formato ISO sin zona que
               guardan crear_ciclo/cerrar_ciclo (datetime.now().isoformat()).
        ultimo: fila del ciclo de mayor id (puede no estar cerrado), o None.
        """
        with self._lock:
            total = self._conn.execute(
                "SELECT COALESCE(MAX(numero_ciclo), 0) FROM ciclos"
            ).fetchone()[0]
            hoy = self._conn.execute(
                "SELECT COUNT(*) FROM ciclos WHERE fecha_fin IS NOT NULL AND fecha_fin >= ?",
                (desde,),
            ).fetchone()[0]
            ultimo = self._conn.execute(
                "SELECT * FROM ciclos ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return {"total": total, "hoy": hoy, "ultimo": ultimo}

    def get_ciclos_desde(self, desde: str, terminados: bool, limite: int,
                         hasta: str | None = None) -> list:
        """Ciclos desde `desde` (ISO local sin zona) y, si se da, antes de `hasta`
        (exclusivo), más recientes primero; solo lectura (Ciclos hoy e Historial
        del Menú Principal).

        terminados=False: por fecha_inicio, incluidos los interrumpidos (sin fecha_fin).
        terminados=True:  por fecha_fin (>= desde), el mismo criterio que el conteo
                          "hoy" de get_resumen_ciclos.
        """
        campo = "fecha_fin" if terminados else "fecha_inicio"
        sql = f"SELECT * FROM ciclos WHERE {campo} IS NOT NULL AND {campo} >= ?"
        params: list = [desde]
        if hasta is not None:
            sql += f" AND {campo} < ?"
            params.append(hasta)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limite)
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def get_conteo_resultados(self, desde: str, hasta: str) -> list:
        """Cantidad de ciclos por (tipo_ciclo, resultado) iniciados en [desde, hasta)
        (ISO local sin zona), con el nombre de programa más reciente; solo lectura
        (resumen por periodo de la pantalla Reportes)."""
        with self._lock:
            return self._conn.execute(
                "SELECT tipo_ciclo, resultado, COUNT(*) AS cantidad,"
                " (SELECT c2.nombre_ciclo FROM ciclos c2 WHERE c2.tipo_ciclo = c.tipo_ciclo"
                "  ORDER BY c2.id DESC LIMIT 1) AS nombre_ciclo"
                " FROM ciclos c WHERE fecha_inicio >= ? AND fecha_inicio < ?"
                " GROUP BY tipo_ciclo, resultado",
                (desde, hasta),
            ).fetchall()

    def get_ciclos_con_resultado(self, desde: str, hasta: str, resultado: str,
                                 limite: int, desplazamiento: int) -> tuple[list, int]:
        """D8-5.6: ciclos iniciados en [desde, hasta) (mismo criterio que
        get_conteo_resultados) que cerraron con `resultado`, más recientes
        primero, una página (limite / desplazamiento); y cuántos son en total.
        Solo lectura (Reportes: ciclos de un tipo de fallo)."""
        filtro = " FROM ciclos WHERE fecha_inicio >= ? AND fecha_inicio < ? AND resultado = ?"
        params = (desde, hasta, resultado)
        with self._lock:
            total = self._conn.execute("SELECT COUNT(*)" + filtro, params).fetchone()[0]
            filas = self._conn.execute(
                "SELECT *" + filtro + " ORDER BY id DESC LIMIT ? OFFSET ?",
                (*params, limite, desplazamiento),
            ).fetchall()
        return filas, total

    def get_ciclos_periodo(self, desde: str, hasta: str) -> list[dict]:
        """Dashboard de Reportes (REP-03..11): una fila por ciclo iniciado en
        [desde, hasta) (ISO local sin zona; usa idx_ciclos_fecha), por fecha de
        inicio y luego id. Solo lectura, una consulta."""
        with self._lock:
            filas = self._conn.execute(
                "SELECT id, numero_ciclo, fecha_inicio, fecha_fin, tipo_ciclo, nombre_ciclo,"
                " numero_programa, resultado, operador, avisos_ticket"
                " FROM ciclos WHERE fecha_inicio >= ? AND fecha_inicio < ?"
                " ORDER BY fecha_inicio, id",
                (desde, hasta),
            ).fetchall()
        return [dict(f) for f in filas]

    def get_alarmas_periodo(self, desde: str, hasta: str) -> list[dict]:
        """Dashboard de Reportes (REP-10): código, nivel y título de las alarmas
        con `aparecida` en [desde, hasta) (usa idx_alarmas_aparecida). Solo
        lectura, una consulta."""
        with self._lock:
            filas = self._conn.execute(
                "SELECT codigo, nivel, titulo FROM alarmas_historial"
                " WHERE aparecida >= ? AND aparecida < ? ORDER BY aparecida, id",
                (desde, hasta),
            ).fetchall()
        return [dict(f) for f in filas]

    # ------------------------------------------------------------------
    # Lecturas
    # ------------------------------------------------------------------

    def insertar_lectura(
        self,
        ciclo_id: int,
        timestamp_rel: str,
        timestamp_abs: str,
        fase_codigo: str,
        temp,
        pres,
        para_imprimir: bool = False,
        temp_principal=None,
        valor_1=None,
        valor_2=None,
        valor_3=None,
    ):
        """`valor_1..valor_3` (TIR-07): el valor de cada columna del ticket del
        ciclo, en el orden de `ciclos.columnas_ticket`."""
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO lecturas
                    (ciclo_id, timestamp_rel, timestamp_abs, fase_codigo,
                     temp_camara, pres_camara, para_imprimir, temp_principal,
                     valor_1, valor_2, valor_3)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    ciclo_id,
                    timestamp_rel,
                    timestamp_abs,
                    fase_codigo,
                    round(temp, 2) if temp is not None else None,
                    round(pres, 2) if pres is not None else None,
                    1 if para_imprimir else 0,
                    round(temp_principal, 2) if temp_principal is not None else None,
                    _redondear(valor_1), _redondear(valor_2), _redondear(valor_3),
                ),
            )
            self._conn.commit()

    def get_lecturas_ciclo(self, ciclo_id: int) -> list:
        """Todas las lecturas de un ciclo (para la gráfica)."""
        with self._lock:
            return self._conn.execute(
                "SELECT * FROM lecturas WHERE ciclo_id=? ORDER BY id",
                (ciclo_id,),
            ).fetchall()

    def get_lecturas_para_imprimir(self, ciclo_id: int) -> list:
        """Sólo las lecturas marcadas para el ticket."""
        with self._lock:
            return self._conn.execute(
                "SELECT * FROM lecturas WHERE ciclo_id=? AND para_imprimir=1 ORDER BY id",
                (ciclo_id,),
            ).fetchall()

    # ------------------------------------------------------------------
    # Gráfica de la pantalla de ciclo en curso
    # ------------------------------------------------------------------

    def insertar_lectura_grafica(self, ciclo_id: int, t_s: float, fase: str,
                                 temp_camara, temp_ref, pres_camara, temp_2_camara=None):
        def r(v):
            return round(v, 2) if v is not None else None
        with self._lock:
            self._conn.execute(
                "INSERT INTO lecturas_grafica"
                " (ciclo_id, t_s, fase, temp_camara, temp_ref, pres_camara, temp_2_camara)"
                " VALUES (?,?,?,?,?,?,?)",
                (ciclo_id, round(t_s, 3), fase or "", r(temp_camara), r(temp_ref), r(pres_camara),
                 r(temp_2_camara)),
            )
            self._conn.commit()

    def get_lecturas_grafica(self, ciclo_id: int, desde_id: int | None = None) -> list:
        """Lecturas de la gráfica del ciclo; con desde_id, solo las posteriores a ese id."""
        with self._lock:
            return self._conn.execute(
                "SELECT * FROM lecturas_grafica WHERE ciclo_id=? AND id>? ORDER BY id",
                (ciclo_id, desde_id or 0),
            ).fetchall()

    # ------------------------------------------------------------------
    # Duración por fase
    # ------------------------------------------------------------------

    def abrir_fase(self, ciclo_id: int, fase: str, inicio_s: float):
        with self._lock:
            self._conn.execute(
                "INSERT INTO ciclo_fases (ciclo_id, fase, inicio_s) VALUES (?,?,?)",
                (ciclo_id, fase, inicio_s),
            )
            self._conn.commit()

    def cerrar_fase_abierta(self, ciclo_id: int, fin_s: float):
        """Cierra la fase en curso del ciclo (si la hay) con su duración."""
        with self._lock:
            self._conn.execute(
                "UPDATE ciclo_fases SET fin_s=?, duracion_s=?-inicio_s"
                " WHERE ciclo_id=? AND fin_s IS NULL",
                (fin_s, fin_s, ciclo_id),
            )
            self._conn.commit()

    def get_fases_ciclo(self, ciclo_id: int) -> list:
        with self._lock:
            return self._conn.execute(
                "SELECT * FROM ciclo_fases WHERE ciclo_id=? ORDER BY id", (ciclo_id,)
            ).fetchall()

    def get_duraciones_referencia(self, tipo_ciclo: str) -> dict[str, float]:
        """Duración total por fase (fase_ciclo -> s) del último ciclo COMPLETADO
        del mismo programa que tenga registro de fases; {} si no hay ninguno."""
        with self._lock:
            fila = self._conn.execute(
                "SELECT c.id FROM ciclos c"
                " WHERE c.tipo_ciclo=? AND c.resultado='COMPLETADO'"
                " AND EXISTS (SELECT 1 FROM ciclo_fases f WHERE f.ciclo_id=c.id)"
                " ORDER BY c.id DESC LIMIT 1",
                (tipo_ciclo,),
            ).fetchone()
            if fila is None:
                return {}
            filas = self._conn.execute(
                "SELECT fase, SUM(duracion_s) FROM ciclo_fases"
                " WHERE ciclo_id=? AND duracion_s IS NOT NULL GROUP BY fase",
                (fila[0],),
            ).fetchall()
        return {fase: total for fase, total in filas}

    # ------------------------------------------------------------------
    # Historial de alarmas
    # ------------------------------------------------------------------

    def insertar_alarma(self, codigo, nivel, titulo, origen, descripcion, valores_json,
                        aparecida, resuelta, ciclo_id) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO alarmas_historial (codigo, nivel, titulo, origen, "
                "descripcion_inicial, valores_json, aparecida, resuelta, ciclo_id) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (codigo, nivel, titulo, origen or "", descripcion, valores_json,
                 aparecida, resuelta, ciclo_id),
            )
            self._conn.commit()
            return cur.lastrowid

    def marcar_alarma_resuelta(self, id_, resuelta, descripcion_final, valores_json):
        with self._lock:
            self._conn.execute(
                "UPDATE alarmas_historial SET resuelta=?, descripcion_final=?, valores_json=? "
                "WHERE id=?",
                (resuelta, descripcion_final, valores_json, id_),
            )
            self._conn.commit()

    def marcar_alarma_reconocida(self, id_, usuario, en):
        with self._lock:
            self._conn.execute(
                "UPDATE alarmas_historial SET reconocida_por=?, reconocida_en=? WHERE id=?",
                (usuario, en, id_),
            )
            self._conn.commit()

    def get_alarmas_historial(self, desde: str | None = None, hasta: str | None = None,
                              nivel: str | None = None, limite: int = 200) -> list[dict]:
        condiciones, args = [], []
        if desde:
            condiciones.append("aparecida >= ?")
            args.append(desde)
        if hasta:
            condiciones.append("aparecida <= ?")
            args.append(hasta)
        if nivel:
            condiciones.append("nivel = ?")
            args.append(nivel)
        where = f"WHERE {' AND '.join(condiciones)}" if condiciones else ""
        with self._lock:
            filas = self._conn.execute(
                f"SELECT * FROM alarmas_historial {where} ORDER BY aparecida DESC, id DESC "
                "LIMIT ?", (*args, int(limite)),
            ).fetchall()
        return [dict(f) for f in filas]

    def get_alarmas_de_ciclo(self, ciclo_id: int, limite: int = 500,
                             espera_s: float | None = None) -> list[dict]:
        """FC-03/FC-13 (tanda 21): filas de alarmas_historial de un ciclo, en
        orden cronológico (aparecida ascendente; a igual hora, por id),
        incluidas las resueltas. Con `espera_s` (RAC-02: llamada desde el
        tick, como TMG-02) no espera el candado más de ese tiempo: lanza
        TimeoutError."""
        if espera_s is None:
            self._lock.acquire()
        elif not self._lock.acquire(timeout=espera_s):
            raise TimeoutError("base ocupada")
        try:
            filas = self._conn.execute(
                "SELECT * FROM alarmas_historial WHERE ciclo_id = ? "
                "ORDER BY aparecida ASC, id ASC LIMIT ?", (int(ciclo_id), int(limite)),
            ).fetchall()
        finally:
            self._lock.release()
        return [dict(f) for f in filas]

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------

    def close(self):
        with self._lock:
            try:
                self._conn.close()
                logger.info("SQLite cerrado.")
            except Exception as e:
                logger.warning("Error cerrando SQLite: %s", e)

    # ------------------------------------------------------------------
    # Usuarios
    # ------------------------------------------------------------------

    def crear_usuario(
        self,
        nombre: str,
        usuario: str,
        hash_pw: str,
        rol: str = "operador",
        activo: int = 1,
        creado_por: str = "",
        codigo_creacion: str = "",
    ) -> int:
        """Inserta un usuario. Lanza sqlite3.IntegrityError si `usuario` ya
        existe sin distinguir mayúsculas (incluidos inactivos; U11, D11-6.4).
        La comprobación va con el candado tomado, en el mismo bloque que el
        INSERT, para que dos altas en paralelo no la pasen ambas."""
        buscado = normalizar_usuario(usuario)
        with self._lock:
            if any(normalizar_usuario(f[0]) == buscado
                   for f in self._conn.execute("SELECT usuario FROM usuarios")):
                raise sqlite3.IntegrityError(f"usuario ya existe: {usuario!r}")
            cur = self._conn.execute(
                "INSERT INTO usuarios (nombre, usuario, hash_pw, rol, activo,"
                " creado_por, creado_en, codigo_creacion)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (nombre, usuario, hash_pw, rol, activo,
                 creado_por, datetime.now().isoformat(), codigo_creacion),
            )
            self._conn.commit()
            return cur.lastrowid

    def existe_usuario(self, usuario: str) -> bool:
        """True si ya hay un usuario con ese nombre, activo, inactivo o
        eliminado (T30-03: el nombre de un eliminado no se reutiliza), sin
        distinguir mayúsculas. Se compara en Python con normalizar_usuario
        (NFKC + casefold; SAF-01 de U11) porque LOWER/NOCASE de SQLite solo
        pliegan ASCII (no la Ñ ni acentos ni las formas de ancho completo)."""
        buscado = normalizar_usuario(usuario)
        with self._lock:
            filas = self._conn.execute("SELECT usuario FROM usuarios").fetchall()
        return any(normalizar_usuario(f["usuario"]) == buscado for f in filas)

    def get_usuario_by_username(self, usuario: str) -> dict | None:
        """Usuario ACTIVO para iniciar sesión, sin distinguir mayúsculas (U11,
        D11-6.4; normalizar_usuario, como existe_usuario). Si en una base
        antigua dos usuarios difieren solo en mayúsculas, decide la
        coincidencia exacta; sin ella no se elige ninguno (None). Un candidato
        inactivo o eliminado (T30-03) cuenta para esa decisión pero nunca se
        devuelve."""
        buscado = normalizar_usuario(usuario)
        with self._lock:
            filas = [dict(f) for f in self._conn.execute("SELECT * FROM usuarios")]
        candidatos = [f for f in filas if normalizar_usuario(f["usuario"]) == buscado]
        exacto = [f for f in candidatos if f["usuario"] == usuario]
        elegido = exacto[0] if exacto else (candidatos[0] if len(candidatos) == 1 else None)
        if elegido is None or elegido["activo"] != 1 or elegido.get("eliminado"):
            return None
        return elegido

    def cuentas_con_clave_semilla(self) -> list[str]:
        """LIC-02: cuentas del sistema activas que conservan el hash semilla
        (nunca se cambió la contraseña). Para el aviso SIS-07."""
        with self._lock:
            filas = self._conn.execute(
                "SELECT usuario, hash_pw FROM usuarios WHERE cuenta_sistema=1"
                " AND creado_por='semilla' AND activo=1 ORDER BY id").fetchall()
        return [f["usuario"] for f in filas if f["hash_pw"] in _HASHES_SEMILLA]

    def fijar_claves_instalacion(self, hashes_por_rol: dict[str, str]) -> list[str]:
        """LIC-02: el asistente de instalación fija la contraseña de las
        cuentas del sistema ({rol: hash}, roles admin e ingeniero), baja
        debe_cambiar_clave y registra `contrasena_fijada_instalacion` (sin la
        contraseña), todo en una transacción: o quedan todas o ninguna. Cada
        rol debe tener exactamente una cuenta del sistema; si no, RuntimeError.
        Devuelve los usuarios actualizados."""
        ahora = datetime.now().isoformat(timespec="seconds")
        usuarios = []
        with self._lock:
            try:
                if self._conn.in_transaction:
                    self._conn.rollback()
                self._conn.execute("BEGIN IMMEDIATE")
                for rol, hash_pw in hashes_por_rol.items():
                    filas = self._conn.execute(
                        "SELECT id, usuario FROM usuarios WHERE cuenta_sistema=1"
                        " AND creado_por='semilla' AND rol=?", (rol,)).fetchall()
                    if len(filas) != 1:
                        raise RuntimeError(f"Se esperaba una cuenta del sistema con rol "
                                           f"'{rol}' y hay {len(filas)}")
                    self._conn.execute(
                        "UPDATE usuarios SET hash_pw=?, debe_cambiar_clave=0 WHERE id=?",
                        (hash_pw, filas[0]["id"]))
                    # BIT-02 (tanda 17): durante la instalación no se escribe en
                    # audit_log; al terminar queda una sola fila `equipo_instalado`
                    _al_log_de_desarrollo("contrasena_fijada_instalacion", "instalación",
                                          "sistema", filas[0]["usuario"],
                                          {"rol": rol, "origen": "asistente de instalación",
                                           "fecha": ahora})
                    usuarios.append(filas[0]["usuario"])
                self._conn.commit()
            except BaseException:
                if self._conn.in_transaction:
                    self._conn.rollback()
                raise
        return usuarios

    def actualizar_password(self, usuario: str, hash_pw: str) -> None:
        """Guarda el nuevo hash y baja la bandera debe_cambiar_clave."""
        with self._lock:
            self._conn.execute(
                "UPDATE usuarios SET hash_pw=?, debe_cambiar_clave=0"
                " WHERE usuario=? AND eliminado=0",
                (hash_pw, usuario),
            )
            self._conn.commit()

    # ── Gestión de usuarios y operadores (O2b, tanda 6) ─────────────────

    _CAMPOS_USUARIO = ("id, nombre, usuario, rol, activo, creado_por, creado_en,"
                       " debe_cambiar_clave, cuenta_sistema")

    def listar_usuarios(self) -> list[dict]:
        """Todos los usuarios (activos e inactivos; sin los eliminados, T30-03),
        SIN el hash, con el último
        ingreso (`login_ok` de audit_log; None si nunca). El ingreso se busca
        sin distinguir mayúsculas (normalizar_usuario), para que Admin e
        Ingeniero encuentren los ingresos registrados como admin/ingeniero
        antes del renombre de U11, sin reescribir la auditoría."""
        with self._lock:
            filas = self._conn.execute(
                f"SELECT {self._CAMPOS_USUARIO} FROM usuarios WHERE eliminado=0"
                " ORDER BY nombre COLLATE NOCASE, id"
            ).fetchall()
            ingresos: dict[str, str] = {}
            for u, ts in self._conn.execute(
                    "SELECT usuario, MAX(ts) FROM audit_log WHERE evento='login_ok' GROUP BY usuario"):
                clave = normalizar_usuario(u)
                if ts and (clave not in ingresos or ts > ingresos[clave]):
                    ingresos[clave] = ts
        resultado = []
        for f in filas:
            d = dict(f)
            d["activo"] = bool(d["activo"])
            d["debe_cambiar_clave"] = bool(d["debe_cambiar_clave"])
            d["cuenta_sistema"] = bool(d["cuenta_sistema"])
            d["ultimo_ingreso"] = ingresos.get(normalizar_usuario(d["usuario"]))
            resultado.append(d)
        return resultado

    def get_usuario_cualquiera(self, usuario: str) -> dict | None:
        """El usuario (activo o no), SIN el hash; None si no existe o está
        eliminado (T30-03)."""
        with self._lock:
            row = self._conn.execute(
                f"SELECT {self._CAMPOS_USUARIO} FROM usuarios WHERE usuario=? AND eliminado=0",
                (usuario,)
            ).fetchone()
        return dict(row) if row else None

    def fijar_activo_usuario(self, usuario: str, activo: bool, rol_protegido: str) -> str:
        """Activa o desactiva. Comprobación y escritura en el mismo bloque con
        el candado tomado: desactivar el último `rol_protegido` activo se
        rechaza. Una cuenta del sistema (U11) no se desactiva. Devuelve "ok",
        "no_existe", "cuenta_sistema", "sin_cambio" o "ultimo_protegido"."""
        with self._lock:
            row = self._conn.execute(
                "SELECT rol, activo, cuenta_sistema FROM usuarios WHERE usuario=? AND eliminado=0",
                (usuario,)).fetchone()
            if row is None:
                return "no_existe"
            if not activo and row["cuenta_sistema"]:
                return "cuenta_sistema"
            if bool(row["activo"]) == bool(activo):
                return "sin_cambio"
            if not activo and row["rol"] == rol_protegido:
                if self._otros_activos(rol_protegido, usuario) == 0:
                    return "ultimo_protegido"
            self._conn.execute("UPDATE usuarios SET activo=? WHERE usuario=?",
                               (1 if activo else 0, usuario))
            self._conn.commit()
            return "ok"

    def restablecer_password(self, usuario: str, hash_pw: str) -> bool:
        """Nuevo hash y cambio obligatorio en el siguiente login. False si no existe."""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE usuarios SET hash_pw=?, debe_cambiar_clave=1"
                " WHERE usuario=? AND eliminado=0",
                (hash_pw, usuario))
            self._conn.commit()
            return cur.rowcount > 0

    def _otros_activos(self, rol: str, usuario: str) -> int:
        """Usuarios activos y no eliminados de `rol` distintos de `usuario`.
        Se llama con el candado tomado."""
        return self._conn.execute(
            "SELECT COUNT(*) FROM usuarios WHERE rol=? AND activo=1 AND eliminado=0"
            " AND usuario<>?", (rol, usuario)).fetchone()[0]

    def eliminar_usuario(self, usuario: str, rol_protegido: str,
                         roles_gestionables=None) -> str:
        """T30-03: marca al usuario como eliminado (y desactivado) sin borrar
        la fila. Comprobación y escritura con el candado tomado, como
        fijar_activo_usuario. Devuelve "ok", "no_existe" (o ya eliminado),
        "cuenta_sistema", "rol_no_gestionable" (su rol fuera de
        `roles_gestionables`, si se da) o "ultimo_protegido" (es el último
        `rol_protegido` activo)."""
        with self._lock:
            row = self._conn.execute(
                "SELECT rol, activo, cuenta_sistema FROM usuarios WHERE usuario=? AND eliminado=0",
                (usuario,)).fetchone()
            if row is None:
                return "no_existe"
            if row["cuenta_sistema"]:
                return "cuenta_sistema"
            if roles_gestionables is not None and row["rol"] not in roles_gestionables:
                return "rol_no_gestionable"
            if (row["activo"] and row["rol"] == rol_protegido
                    and self._otros_activos(rol_protegido, usuario) == 0):
                return "ultimo_protegido"
            self._conn.execute(
                "UPDATE usuarios SET eliminado=1, activo=0 WHERE usuario=? AND eliminado=0",
                (usuario,))
            self._conn.commit()
            return "ok"

    def cambiar_rol_usuario(self, usuario: str, rol_nuevo: str, rol_protegido: str,
                            roles_gestionables=None) -> tuple[str, str | None]:
        """T30-03: cambia el rol. Devuelve (resultado, rol anterior); resultado
        "ok", "sin_cambio", "no_existe", "cuenta_sistema",
        "rol_no_gestionable" (rol actual o nuevo fuera de
        `roles_gestionables`, si se da) o "ultimo_protegido" (dejaría el equipo
        sin un `rol_protegido` activo)."""
        with self._lock:
            row = self._conn.execute(
                "SELECT rol, activo, cuenta_sistema FROM usuarios WHERE usuario=? AND eliminado=0",
                (usuario,)).fetchone()
            if row is None:
                return "no_existe", None
            anterior = row["rol"]
            if row["cuenta_sistema"]:
                return "cuenta_sistema", anterior
            if roles_gestionables is not None and (anterior not in roles_gestionables
                                                   or rol_nuevo not in roles_gestionables):
                return "rol_no_gestionable", anterior
            if anterior == rol_nuevo:
                return "sin_cambio", anterior
            if (row["activo"] and anterior == rol_protegido
                    and self._otros_activos(rol_protegido, usuario) == 0):
                return "ultimo_protegido", anterior
            self._conn.execute("UPDATE usuarios SET rol=? WHERE usuario=? AND eliminado=0",
                               (rol_nuevo, usuario))
            self._conn.commit()
            return "ok", anterior

    def listar_operadores(self, solo_activos: bool = False) -> list[dict]:
        where = "WHERE activo=1 " if solo_activos else ""
        with self._lock:
            filas = self._conn.execute(
                f"SELECT * FROM operadores {where}ORDER BY nombre COLLATE NOCASE, id").fetchall()
        return [{**dict(f), "activo": bool(f["activo"])} for f in filas]

    def crear_operador(self, nombre: str, creado_por: str = "") -> int | None:
        """Id del nuevo operador; None si ya existe uno con ese nombre (sin
        distinguir mayúsculas, activo o no)."""
        buscado = nombre.casefold()
        with self._lock:
            nombres = [f[0] for f in self._conn.execute("SELECT nombre FROM operadores")]
            if any(n.casefold() == buscado for n in nombres):
                return None
            cur = self._conn.execute(
                "INSERT INTO operadores (nombre, activo, creado_por, creado_en) VALUES (?,1,?,?)",
                (nombre, creado_por or "", datetime.now().isoformat(timespec="seconds")))
            self._conn.commit()
            return cur.lastrowid

    def fijar_activo_operador(self, id_: int, activo: bool) -> dict | None:
        """Fila anterior del operador (None si no existe) y aplica el cambio."""
        with self._lock:
            row = self._conn.execute("SELECT * FROM operadores WHERE id=?", (id_,)).fetchone()
            if row is None:
                return None
            self._conn.execute("UPDATE operadores SET activo=? WHERE id=?",
                               (1 if activo else 0, id_))
            self._conn.commit()
        return {**dict(row), "activo": bool(row["activo"])}

    # ── Catálogo de carga (RCB-08, 19-nov) ───────────────────────────────
    # Baja lógica: un código no se borra ni se reutiliza para otra fila; darlo
    # de alta otra vez lo reactiva con su nombre nuevo.

    def listar_catalogo_carga(self, solo_activos: bool = False) -> list[dict]:
        where = "WHERE activo=1 " if solo_activos else ""
        with self._lock:
            filas = self._conn.execute(
                f"SELECT * FROM catalogo_carga {where}ORDER BY nombre COLLATE NOCASE, codigo"
            ).fetchall()
        return [dict(f) for f in filas]

    def catalogo_carga_activo(self) -> dict[str, str]:
        """{codigo: nombre} de los elementos activos (RCB-04.3)."""
        with self._lock:
            filas = self._conn.execute(
                "SELECT codigo, nombre FROM catalogo_carga WHERE activo=1").fetchall()
        return {f["codigo"]: f["nombre"] for f in filas}

    def catalogo_carga_por_codigo(self) -> dict[str, dict]:
        """{codigo: {"nombre", "activo"}} de todo el catálogo (vista previa del CSV)."""
        with self._lock:
            filas = self._conn.execute(
                "SELECT codigo, nombre, activo FROM catalogo_carga").fetchall()
        return {f["codigo"]: {"nombre": f["nombre"], "activo": bool(f["activo"])} for f in filas}

    def get_elemento_catalogo(self, id_: int) -> dict | None:
        with self._lock:
            fila = self._conn.execute("SELECT * FROM catalogo_carga WHERE id=?", (id_,)).fetchone()
        return dict(fila) if fila else None

    def alta_catalogo_carga(self, codigo: str, nombre: str, usuario: str) -> tuple[str, dict | None]:
        """("alta", None), ("reactivado", fila anterior) si el código estaba de
        baja, o ("existe", fila) si está activo (sin cambios)."""
        ahora = datetime.now().isoformat(timespec="seconds")
        with self._lock:
            fila = self._conn.execute("SELECT * FROM catalogo_carga WHERE codigo=?",
                                      (codigo,)).fetchone()
            if fila is not None and fila["activo"]:
                return "existe", dict(fila)
            if fila is not None:
                self._conn.execute(
                    "UPDATE catalogo_carga SET nombre=?, activo=1, modificado=?, modificado_por=? "
                    "WHERE id=?", (nombre, ahora, usuario or "", fila["id"]))
                self._conn.commit()
                return "reactivado", dict(fila)
            self._conn.execute(
                "INSERT INTO catalogo_carga (codigo, nombre, activo, creado, modificado, "
                "modificado_por) VALUES (?,?,1,?,?,?)", (codigo, nombre, ahora, ahora, usuario or ""))
            self._conn.commit()
            return "alta", None

    def modificar_catalogo_carga(self, id_: int, usuario: str, nombre: str | None = None,
                                 activo: bool | None = None) -> dict | None:
        """Fila anterior (None si no existe) y aplica el nombre y/o el estado."""
        ahora = datetime.now().isoformat(timespec="seconds")
        with self._lock:
            fila = self._conn.execute("SELECT * FROM catalogo_carga WHERE id=?", (id_,)).fetchone()
            if fila is None:
                return None
            nuevo_nombre = fila["nombre"] if nombre is None else nombre
            nuevo_activo = fila["activo"] if activo is None else (1 if activo else 0)
            self._conn.execute(
                "UPDATE catalogo_carga SET nombre=?, activo=?, modificado=?, modificado_por=? "
                "WHERE id=?", (nuevo_nombre, nuevo_activo, ahora, usuario or "", id_))
            self._conn.commit()
        return dict(fila)

    def aplicar_catalogo_carga(self, filas: list[tuple[str, str]], usuario: str) -> dict:
        """RCB-08.3/08.6: altas, cambios de nombre y reactivaciones en una sola
        transacción (todo o nada). Devuelve los conteos."""
        ahora = datetime.now().isoformat(timespec="seconds")
        conteo = {"altas": 0, "cambios": 0, "reactivados": 0}
        with self._lock:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                for codigo, nombre in filas:
                    fila = self._conn.execute(
                        "SELECT id, nombre, activo FROM catalogo_carga WHERE codigo=?",
                        (codigo,)).fetchone()
                    if fila is None:
                        self._conn.execute(
                            "INSERT INTO catalogo_carga (codigo, nombre, activo, creado, "
                            "modificado, modificado_por) VALUES (?,?,1,?,?,?)",
                            (codigo, nombre, ahora, ahora, usuario or ""))
                        conteo["altas"] += 1
                        continue
                    if fila["nombre"] == nombre and fila["activo"]:
                        continue
                    self._conn.execute(
                        "UPDATE catalogo_carga SET nombre=?, activo=1, modificado=?, "
                        "modificado_por=? WHERE id=?", (nombre, ahora, usuario or "", fila["id"]))
                    conteo["cambios" if fila["nombre"] != nombre else "reactivados"] += 1
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return conteo

    def seed_admin_if_empty(self) -> None:
        """Con la tabla vacía crea las cuentas del sistema `Admin` e
        `Ingeniero` (U11), marcadas y obligadas a cambiar la contraseña en el
        primer login."""
        with self._lock:
            count = self._conn.execute(
                "SELECT COUNT(*) FROM usuarios"
            ).fetchone()[0]
            if count == 0:
                for nombre, usuario, rol, hash_pw in _USUARIOS_SEMILLA:
                    self._conn.execute(
                        "INSERT INTO usuarios (nombre, usuario, hash_pw, rol, activo,"
                        " creado_por, creado_en, debe_cambiar_clave, cuenta_sistema)"
                        " VALUES (?,?,?,?,1,'semilla',?,1,1)",
                        (nombre, usuario, hash_pw, rol, datetime.now().isoformat()),
                    )
                self._conn.commit()

    def get_ciclos_rango(
        self,
        desde: str | None = None,
        hasta: str | None = None,
        limite: int = 100,
    ) -> list:
        with self._lock:
            conditions: list[str] = []
            params: list = []
            if desde:
                conditions.append("fecha_inicio >= ?")
                params.append(desde)
            if hasta:
                conditions.append("fecha_inicio <= ?")
                params.append(hasta + "T23:59:59")
            where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
            params.append(limite)
            return self._conn.execute(
                f"SELECT * FROM ciclos {where} ORDER BY id DESC LIMIT ?",
                params,
            ).fetchall()
