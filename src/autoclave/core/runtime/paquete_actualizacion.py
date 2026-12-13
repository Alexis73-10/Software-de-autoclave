# autoclave/core/runtime/paquete_actualizacion.py
#
# Actualización silenciosa con paquete firmado (ASI, 8-dic; decisiones de
# Cristian Cubides en docs/mis_plans/planeacion_actualizacion_silenciosa.md).
#
# Una actualización solo reemplaza la carpeta `programa`: no toca la unidad,
# la red del módulo, la zona, la estación ni `datos`. La entrega deja en la
# raíz de la USB, junto al Setup:
#
#   Autoclave_Actualizacion_<semver>.zip    la carpeta programa completa
#   Autoclave_Actualizacion_<semver>.json   manifiesto: versión y SHA-256 de
#                                           cada archivo del zip
#   SHA256SUMS.txt (+ .firma)               incluye el zip y el manifiesto
#
# Cadena de confianza: firma Ed25519 de Especifika → SHA256SUMS.txt → suma del
# manifiesto → suma de cada archivo. La comprueban dos veces:
#   1. el backend, en la sesión del usuario, antes y durante la extracción a
#      datos\actualizacion\nuevo\ (con barra de progreso);
#   2. la tarea de sistema del arranque siguiente (aplicar_actualizacion.ps1,
#      con `Autoclave.exe --rol verificar-actualizacion` del programa vigente)
#      sobre una copia que el usuario ya no puede escribir, justo antes de
#      cambiar la carpeta. datos\ es escribible por Usuarios: sin la segunda
#      verificación un usuario podría colar archivos en `programa`.
#
# Este módulo es puro (sin FastAPI ni Qt): lo usan la entrega
# (tools/entrega/compilar_entrega.py), el backend, el lanzador y el rol.

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
import zipfile
from pathlib import Path, PurePosixPath

from autoclave.core.runtime import actualizacion as act

PREFIJO = "Autoclave_Actualizacion_"
PATRON_PAQUETE = re.compile(
    r"^Autoclave_Actualizacion_(\d+\.\d+\.\d+(?:-(?:alpha|beta|rc)\.\d+)?)\.zip$",
    re.IGNORECASE)
FORMATO_MANIFIESTO = 1
PRODUCTO = "Autoclave"
EJECUTABLE = "Autoclave.exe"

# datos\actualizacion\ (la misma carpeta que el pedido de ACT)
SUBCARPETA_NUEVO = "nuevo"           # programa extraído y verificado
NOMBRE_META = "_asi"                 # dentro de nuevo\: manifiesto, sumas y firma
NOMBRE_PEDIDO_APLICAR = "aplicar.json"
NOMBRE_ARRANQUE_OK = "arranque_ok.json"
NOMBRE_RESULTADO_ASI = "resultado_asi.json"   # lo escribe la tarea de sistema
# SAF-B05: <programa>\.asi\verificando.json, de la tarea de sistema (Usuarios
# lo lee y no lo escribe) mientras la versión nueva espera su marca de arranque
SUBCARPETA_ASI_PROGRAMA = ".asi"
NOMBRE_VERIFICANDO = "verificando.json"
NOMBRE_PAQUETE_LOCAL = "paquete.zip"

# Topes: el paquete real ronda 300 MB descomprimido
TOPE_ARCHIVOS = 20000
TOPE_BYTES = 3 * 1024 ** 3
# El lanzador no abre Autoclave mientras haya una aplicación pendiente más
# nueva que esto (la tarea de sistema la consume en el arranque y vuelve a
# abrir Autoclave al terminar). Pasado el tope abre igual (nunca sin software).
TOPE_PENDIENTE_S = 10 * 60


class ErrorPaquete(Exception):
    def __init__(self, codigo: str, detalle: str = ""):
        super().__init__(f"{codigo}: {detalle}" if detalle else codigo)
        self.codigo = codigo
        self.detalle = detalle


# ── nombres ─────────────────────────────────────────────────────────────────

def nombre_paquete(semver: str) -> str:
    return f"{PREFIJO}{semver}.zip"


def nombre_manifiesto(semver: str) -> str:
    return f"{PREFIJO}{semver}.json"


def version_de_paquete(nombre: str) -> str | None:
    m = PATRON_PAQUETE.match(Path(str(nombre)).name)
    return m.group(1) if m else None


def _sha256_bytes(datos: bytes) -> str:
    return hashlib.sha256(datos).hexdigest()


def ruta_segura(nombre: str) -> str | None:
    """Nombre relativo normalizado con «/» o None si no es seguro (absoluto,
    con unidad, con «..», vacío o con caracteres de control)."""
    if not isinstance(nombre, str) or not nombre or len(nombre) > 400:
        return None
    if any(ord(c) < 32 for c in nombre) or ":" in nombre:
        return None
    n = nombre.replace("\\", "/")
    if n.startswith("/"):
        return None
    partes = [p for p in PurePosixPath(n).parts if p not in ("", ".")]
    if not partes or any(p == ".." for p in partes):
        return None
    return "/".join(partes)


# ── entrega: crear el paquete ──────────────────────────────────────────────

def crear_paquete(carpeta_programa: Path, version: str, destino: Path,
                  version_minima: str | None = None,
                  requiere_setup: bool = False) -> tuple[Path, Path]:
    """Comprime `carpeta_programa` (dist/Autoclave) en el zip del paquete y
    escribe el manifiesto. Devuelve (zip, manifiesto)."""
    carpeta_programa = Path(carpeta_programa)
    destino = Path(destino)
    if not (carpeta_programa / EJECUTABLE).is_file():
        raise ErrorPaquete("sin_ejecutable", str(carpeta_programa))
    archivos: dict[str, str] = {}
    total = 0
    zip_ruta = destino / nombre_paquete(version)
    tmp = zip_ruta.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        for ruta in sorted(p for p in carpeta_programa.rglob("*") if p.is_file()):
            rel = ruta.relative_to(carpeta_programa).as_posix()
            if ruta_segura(rel) != rel:
                raise ErrorPaquete("nombre_invalido", rel)
            archivos[rel] = act.sha256_archivo(ruta)
            total += ruta.stat().st_size
            z.write(ruta, rel)
    manifiesto = {
        "formato": FORMATO_MANIFIESTO,
        "producto": PRODUCTO,
        "version": version,
        "version_minima": version_minima,
        "requiere_setup": bool(requiere_setup),
        "total_bytes": total,
        "archivos": archivos,
    }
    man_ruta = destino / nombre_manifiesto(version)
    man_ruta.write_bytes(json.dumps(manifiesto, ensure_ascii=True, indent=1,
                                    sort_keys=True).encode("ascii"))
    os.replace(tmp, zip_ruta)
    return zip_ruta, man_ruta


def comprobar_paquete(zip_ruta: Path, manifiesto_ruta: Path) -> dict:
    """Relectura del paquete recién creado (compilar_entrega, antes de
    firmar): manifiesto válido y cada archivo del zip con su suma, sin
    sobrantes ni faltantes. Devuelve el manifiesto; lanza ErrorPaquete."""
    m = leer_manifiesto(Path(manifiesto_ruta).read_bytes())
    vistos: set[str] = set()
    with zipfile.ZipFile(zip_ruta) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            rel = ruta_segura(info.filename)
            if rel is None or rel not in m["archivos"] or rel in vistos:
                raise ErrorPaquete("contenido_invalido", info.filename)
            vistos.add(rel)
            h = hashlib.sha256()
            with z.open(info) as fo:
                for b in iter(lambda: fo.read(1024 * 1024), b""):
                    h.update(b)
            if h.hexdigest() != m["archivos"][rel]:
                raise ErrorPaquete("suma_distinta", rel)
    faltan = set(m["archivos"]) - vistos
    if faltan:
        raise ErrorPaquete("contenido_incompleto", sorted(faltan)[0])
    return m


# ── manifiesto ──────────────────────────────────────────────────────────────

def leer_manifiesto(crudo: bytes) -> dict:
    """Valida la forma del manifiesto (lanza ErrorPaquete `manifiesto_invalido`)."""
    try:
        m = json.loads(crudo.decode("ascii"))
    except (UnicodeDecodeError, ValueError):
        raise ErrorPaquete("manifiesto_invalido", "no es JSON ASCII")
    if not isinstance(m, dict) or m.get("formato") != FORMATO_MANIFIESTO \
            or m.get("producto") != PRODUCTO:
        raise ErrorPaquete("manifiesto_invalido", "formato o producto")
    version = m.get("version")
    if not isinstance(version, str) or act.version_de_nombre(
            f"Autoclave_Setup_{version}.exe") != version:
        raise ErrorPaquete("manifiesto_invalido", "versión")
    minima = m.get("version_minima")
    if minima is not None and (not isinstance(minima, str) or act.version_de_nombre(
            f"Autoclave_Setup_{minima}.exe") != minima):
        raise ErrorPaquete("manifiesto_invalido", "versión mínima")
    if not isinstance(m.get("requiere_setup"), bool):
        raise ErrorPaquete("manifiesto_invalido", "requiere_setup")
    archivos = m.get("archivos")
    if not isinstance(archivos, dict) or not archivos or len(archivos) > TOPE_ARCHIVOS:
        raise ErrorPaquete("manifiesto_invalido", "archivos")
    vistos = set()
    for rel, suma in archivos.items():
        if ruta_segura(rel) != rel or not re.fullmatch(r"[0-9a-f]{64}", str(suma)):
            raise ErrorPaquete("manifiesto_invalido", f"archivo {rel!r}")
        clave = rel.lower()
        if clave in vistos:   # Windows no distingue mayúsculas
            raise ErrorPaquete("manifiesto_invalido", f"repetido {rel!r}")
        vistos.add(clave)
    if EJECUTABLE not in archivos:
        raise ErrorPaquete("manifiesto_invalido", "sin Autoclave.exe")
    total = m.get("total_bytes")
    if not isinstance(total, int) or total < 0 or total > TOPE_BYTES:
        raise ErrorPaquete("manifiesto_invalido", "total_bytes")
    return m


def regla_version(manifiesto: dict, instalada: str) -> str | None:
    """None si se puede aplicar; si no, el código del rechazo."""
    version = manifiesto["version"]
    rel = act.relacion(version, instalada)
    if rel == "anterior":
        return "version_anterior"
    if manifiesto.get("requiere_setup"):
        return "requiere_setup"
    minima = manifiesto.get("version_minima")
    if minima and act.relacion(instalada, minima) == "anterior":
        return "requiere_setup"
    return None


def manifiesto_firmado(carpeta: Path, version: str, clave=None) -> tuple[dict, dict]:
    """Lee y valida el manifiesto de `version` en `carpeta` contra el
    SHA256SUMS.txt firmado de esa misma carpeta. Devuelve (manifiesto, sumas).
    Lanza ErrorPaquete."""
    sumas, motivo = act.sumas_firmadas(Path(carpeta), clave)
    if motivo:
        raise ErrorPaquete(motivo)
    nombre = nombre_manifiesto(version)
    esperada = sumas.get(nombre.lower())
    if not esperada:
        raise ErrorPaquete("sin_suma", nombre)
    try:
        crudo = (Path(carpeta) / nombre).read_bytes()
    except OSError:
        raise ErrorPaquete("sin_manifiesto", nombre)
    if _sha256_bytes(crudo) != esperada:
        raise ErrorPaquete("suma_distinta", nombre)
    m = leer_manifiesto(crudo)
    if m["version"] != version:
        raise ErrorPaquete("manifiesto_invalido", "la versión no coincide con el nombre")
    return m, sumas


# ── USB: candidatos ─────────────────────────────────────────────────────────

def candidatos_en(raiz: Path, instalada: str, clave=None) -> list[dict]:
    """Paquetes de la raíz de `raiz` con su estado (`ok` o el código del
    rechazo), como act.candidatos_en para los Setups. Nunca lanza."""
    salida = []
    try:
        nombres = sorted(p.name for p in Path(raiz).iterdir() if p.is_file())
    except OSError:
        return salida
    for nombre in nombres:
        version = version_de_paquete(nombre)
        if not version:
            continue
        item = {"archivo": nombre, "version": version, "estado": "ok",
                "relacion": act.relacion(version, instalada), "bytes": None}
        try:
            item["bytes"] = (Path(raiz) / nombre).stat().st_size
            m, sumas = manifiesto_firmado(Path(raiz), version, clave)
            if nombre.lower() not in sumas:
                raise ErrorPaquete("sin_suma", nombre)
            rechazo = regla_version(m, instalada)
            if rechazo:
                item["estado"] = rechazo
        except ErrorPaquete as e:
            item["estado"] = e.codigo
        except Exception:
            item["estado"] = "error"
        salida.append(item)
    return salida


# ── preparación (backend): copiar, verificar y extraer ─────────────────────

def _copiar_con_progreso(origen: Path, destino: Path, progreso, peso: float, base: float,
                         bloque: int = 1024 * 1024) -> str:
    total = max(1, origen.stat().st_size)
    h = hashlib.sha256()
    hecho = 0
    with open(origen, "rb") as fo, open(destino, "wb") as fd:
        while True:
            b = fo.read(bloque)
            if not b:
                break
            fd.write(b)
            h.update(b)
            hecho += len(b)
            if progreso:
                progreso(base + peso * hecho / total)
        fd.flush()
        os.fsync(fd.fileno())
    return h.hexdigest()


def borrar_arbol(ruta: Path) -> None:
    shutil.rmtree(ruta, ignore_errors=True)


def preparar(raiz_usb: Path, archivo: str, instalada: str, carpeta_datos: Path,
             progreso=None, clave=None) -> dict:
    """Copia el paquete de la USB a datos\\actualizacion, lo verifica y lo
    extrae a datos\\actualizacion\\nuevo\\ comprobando cada archivo. Deja en
    nuevo\\_asi\\ el manifiesto, SHA256SUMS.txt y su firma para la segunda
    verificación. `progreso(fraccion 0..1)`. Devuelve el manifiesto. Ante
    cualquier fallo borra lo extraído y lanza ErrorPaquete."""
    raiz_usb = Path(raiz_usb)
    version = version_de_paquete(archivo)
    if not version or Path(archivo).name != archivo:
        raise ErrorPaquete("archivo_invalido", str(archivo))
    m, sumas = manifiesto_firmado(raiz_usb, version, clave)
    esperada_zip = sumas.get(archivo.lower())
    if not esperada_zip:
        raise ErrorPaquete("sin_suma", archivo)
    rechazo = regla_version(m, instalada)
    if rechazo:
        raise ErrorPaquete(rechazo, version)
    carpeta = act.carpeta_pedido(Path(carpeta_datos))
    carpeta.mkdir(parents=True, exist_ok=True)
    nuevo = carpeta / SUBCARPETA_NUEVO
    borrar_arbol(nuevo)
    zip_local = carpeta / NOMBRE_PAQUETE_LOCAL
    origen = raiz_usb / archivo
    try:
        libre = shutil.disk_usage(carpeta).free
        necesario = origen.stat().st_size + m["total_bytes"] + act.MARGEN_ESPACIO
        if libre < necesario:
            raise ErrorPaquete("sin_espacio", f"{libre} < {necesario}")
        # 1. copia (40 %) con la suma calculada al vuelo
        if _copiar_con_progreso(origen, zip_local, progreso, 0.4, 0.0) != esperada_zip:
            raise ErrorPaquete("suma_distinta", archivo)
        # 2. extracción verificada (60 %)
        _extraer(zip_local, m, nuevo, progreso)
        meta = nuevo / NOMBRE_META
        meta.mkdir()
        shutil.copy2(raiz_usb / nombre_manifiesto(version), meta / nombre_manifiesto(version))
        shutil.copy2(raiz_usb / act.ARCHIVO_SUMAS, meta / act.ARCHIVO_SUMAS)
        shutil.copy2(raiz_usb / act.firma.ARCHIVO_FIRMA, meta / act.firma.ARCHIVO_FIRMA)
    except ErrorPaquete:
        borrar_arbol(nuevo)
        raise
    except OSError as e:
        borrar_arbol(nuevo)
        raise ErrorPaquete("copia_fallida", f"{type(e).__name__}: {e}")
    finally:
        try:
            zip_local.unlink()
        except OSError:
            pass
    if progreso:
        progreso(1.0)
    return m


def _extraer(zip_local: Path, manifiesto: dict, destino: Path, progreso) -> None:
    archivos = manifiesto["archivos"]
    total = max(1, manifiesto["total_bytes"])
    hecho = 0
    vistos: set[str] = set()
    destino.mkdir(parents=True)
    raiz = destino.resolve()
    with zipfile.ZipFile(zip_local) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            rel = ruta_segura(info.filename)
            if rel is None or rel not in archivos or rel in vistos:
                raise ErrorPaquete("contenido_invalido", info.filename)
            if info.file_size > TOPE_BYTES:
                raise ErrorPaquete("contenido_invalido", f"tamaño {info.filename}")
            vistos.add(rel)
            final = (destino / rel)
            if raiz not in final.resolve().parents:
                raise ErrorPaquete("contenido_invalido", info.filename)
            final.parent.mkdir(parents=True, exist_ok=True)
            h = hashlib.sha256()
            escritos = 0
            with z.open(info) as fo, open(final, "wb") as fd:
                while True:
                    b = fo.read(1024 * 1024)
                    if not b:
                        break
                    escritos += len(b)
                    if escritos > info.file_size or hecho + escritos > TOPE_BYTES:
                        raise ErrorPaquete("contenido_invalido", f"tamaño {info.filename}")
                    fd.write(b)
                    h.update(b)
            if h.hexdigest() != archivos[rel]:
                raise ErrorPaquete("suma_distinta", rel)
            hecho += escritos
            if progreso:
                progreso(0.4 + 0.6 * min(1.0, hecho / total))
    faltan = set(archivos) - vistos
    if faltan:
        raise ErrorPaquete("contenido_incompleto", sorted(faltan)[0])


# ── segunda verificación (rol de la tarea de sistema) ──────────────────────

def verificar_carpeta(carpeta: Path, instalada: str | None = None, clave=None) -> dict:
    """Comprueba que `carpeta` (copia de nuevo\\ que el usuario ya no puede
    escribir) tenga exactamente los archivos del manifiesto firmado de
    `carpeta\\_asi\\`, con sus sumas. Con `instalada`, también la regla de
    versión. Devuelve el manifiesto; lanza ErrorPaquete."""
    carpeta = Path(carpeta)
    meta = carpeta / NOMBRE_META
    candidatos = [p.name for p in meta.glob(f"{PREFIJO}*.json")] if meta.is_dir() else []
    if len(candidatos) != 1:
        raise ErrorPaquete("sin_manifiesto", str(meta))
    version = candidatos[0][len(PREFIJO):-len(".json")]
    m, _sumas = manifiesto_firmado(meta, version, clave)
    if instalada is not None:
        rechazo = regla_version(m, instalada)
        if rechazo:
            raise ErrorPaquete(rechazo, version)
    archivos = m["archivos"]
    presentes = {}
    for ruta in carpeta.rglob("*"):
        if ruta.is_symlink():
            raise ErrorPaquete("contenido_invalido", f"enlace {ruta}")
        if not ruta.is_file():
            continue
        rel = ruta.relative_to(carpeta).as_posix()
        if rel.split("/")[0] == NOMBRE_META:
            continue
        presentes[rel] = ruta
    sobran = set(presentes) - set(archivos)
    if sobran:
        raise ErrorPaquete("contenido_invalido", f"sobra {sorted(sobran)[0]}")
    faltan = set(archivos) - set(presentes)
    if faltan:
        raise ErrorPaquete("contenido_incompleto", sorted(faltan)[0])
    for rel, ruta in presentes.items():
        if act.sha256_archivo(ruta) != archivos[rel]:
            raise ErrorPaquete("suma_distinta", rel)
    return m


# ── pedido de aplicación y marca de arranque ───────────────────────────────

def escribir_pedido_aplicar(carpeta_datos: Path, manifiesto: dict, instalada: str,
                            usuario: str, ahora=None) -> Path:
    ruta = act.carpeta_pedido(Path(carpeta_datos)) / NOMBRE_PEDIDO_APLICAR
    obj = {"version_nueva": manifiesto["version"], "version_anterior": instalada,
           "usuario": str(usuario or ""), "creado": float(ahora if ahora is not None
                                                         else time.time())}
    act._escribir_json(ruta, obj)
    return ruta


def borrar_preparacion(carpeta_datos: Path) -> None:
    carpeta = act.carpeta_pedido(Path(carpeta_datos))
    try:
        (carpeta / NOMBRE_PEDIDO_APLICAR).unlink()
    except OSError:
        pass
    borrar_arbol(carpeta / SUBCARPETA_NUEVO)


def limpiar_sobrante(carpeta_datos: Path) -> None:
    """Arranque del backend sin pedido de aplicación: borra lo extraído y el
    paquete local que hayan quedado (la tarea de sistema nunca borra árboles
    de la carpeta de datos, que Usuarios puede modificar)."""
    carpeta = act.carpeta_pedido(Path(carpeta_datos))
    if (carpeta / NOMBRE_PEDIDO_APLICAR).exists():
        return
    borrar_arbol(carpeta / SUBCARPETA_NUEVO)
    try:
        (carpeta / NOMBRE_PAQUETE_LOCAL).unlink()
    except OSError:
        pass


def aplicacion_pendiente(carpeta_datos: Path, ahora=None, tope_s: float = TOPE_PENDIENTE_S
                         ) -> dict | None:
    """El pedido de aplicación si existe y es reciente (el lanzador no abre
    Autoclave: la tarea de sistema lo consume y lo vuelve a abrir). Un pedido
    vencido o ilegible devuelve None (el lanzador abre igual y lo anota)."""
    ruta = act.carpeta_pedido(Path(carpeta_datos)) / NOMBRE_PEDIDO_APLICAR
    obj = act._leer_json(ruta)
    if not isinstance(obj, dict):
        return None
    creado = obj.get("creado")
    if not isinstance(creado, (int, float)):
        return None
    edad = (ahora if ahora is not None else time.time()) - float(creado)
    if edad < -60 or edad > tope_s:
        return None
    return obj


def vencer_pedido(carpeta_datos: Path) -> bool:
    """Renombra un pedido vencido para que no vuelva a frenar el arranque."""
    ruta = act.carpeta_pedido(Path(carpeta_datos)) / NOMBRE_PEDIDO_APLICAR
    if not ruta.exists():
        return False
    try:
        os.replace(ruta, ruta.with_name(NOMBRE_PEDIDO_APLICAR + ".vencido"))
        return True
    except OSError:
        return False


def marcar_arranque_ok(carpeta_datos: Path, version: str, ahora=None) -> bool:
    """La versión arrancó bien (backend terminado): la tarea de sistema ya no
    la revierte. SAF-B05 (cierre de la beta): devuelve True solo si la marca
    se escribió y se releyó igual. Nunca lanza."""
    ruta = act.carpeta_pedido(Path(carpeta_datos)) / NOMBRE_ARRANQUE_OK
    marca = {"version": version, "fecha": float(ahora if ahora is not None else time.time())}
    try:
        act._escribir_json(ruta, marca)
    except Exception:
        return False
    return act._leer_json(ruta) == marca     # relectura: la tarea lee este mismo archivo


def actualizacion_en_verificacion(carpeta_datos: Path, version: str,
                                  carpeta_programa: Path | None = None) -> bool:
    """SAF-B05: la tarea de sistema cambió el programa a `version` y espera su
    marca de arranque (fase `verificando`). Su estado está en datos\\estacion,
    que Usuarios no lee; la evidencia legible es el resultado `aplicada` que
    deja la tarea antes de abrir Autoclave (`resultado_asi.json`, o `.visto`
    si este arranque ya lo registró) sin una marca de esta versión.
    Revisión SAF-03: como ese resultado está en la misma carpeta que puede
    fallar, la tarea deja además <programa>\\.asi\\verificando.json (Usuarios
    no lo escribe); con `carpeta_programa`, su presencia con esta versión,
    o ilegible, cuenta como en verificación.
    Un resultado que existe pero no se puede leer cuenta como en verificación
    (falla cerrada). Nunca lanza."""
    try:
        carpeta = act.carpeta_pedido(Path(carpeta_datos))
        marca = act._leer_json(carpeta / NOMBRE_ARRANQUE_OK)
        if marca is not None and marca.get("version") == version:
            return False
        if carpeta_programa is not None:
            ruta_v = Path(carpeta_programa) / SUBCARPETA_ASI_PROGRAMA / NOMBRE_VERIFICANDO
            if ruta_v.exists():
                v = act._leer_json(ruta_v)
                if v is None or v.get("version") == version:
                    return True
        for nombre in (NOMBRE_RESULTADO_ASI, NOMBRE_RESULTADO_ASI + ".visto"):
            ruta = carpeta / nombre
            if not ruta.exists():
                continue
            r = act._leer_json(ruta)
            if r is None:
                return True
            return r.get("resultado") == "aplicada" and r.get("version_nueva") == version
        return False
    except Exception:
        return True


def leer_resultado_asi(carpeta_datos: Path) -> dict | None:
    """Lo que dejó la tarea de sistema (aplicada, revertida o rechazada)."""
    obj = act._leer_json(act.carpeta_pedido(Path(carpeta_datos)) / NOMBRE_RESULTADO_ASI)
    return obj if isinstance(obj, dict) else None


def consumir_resultado_asi(carpeta_datos: Path) -> dict | None:
    ruta = act.carpeta_pedido(Path(carpeta_datos)) / NOMBRE_RESULTADO_ASI
    obj = leer_resultado_asi(carpeta_datos)
    if obj is not None:
        try:
            os.replace(ruta, ruta.with_name(NOMBRE_RESULTADO_ASI + ".visto"))
        except OSError:
            pass
    return obj


def registrar_resultado_asi(db, carpeta_datos: Path, version_actual: str | None = None,
                            entidad: str = "/system/update") -> None:
    """Arranque del backend: una fila `software_actualizado` (detalle
    `metodo: paquete`) por lo que dejó la tarea de sistema: `aplicada`,
    `revertida` (la versión nueva no arrancó bien) o `rechazada` (la segunda
    verificación falló). Si la fila no se escribe, el archivo queda para el
    arranque siguiente. Nunca lanza."""
    import logging
    log = logging.getLogger(__name__)
    try:
        from autoclave import _version as ver
        version_actual = version_actual or ver.VERSION_SEMVER
        r = leer_resultado_asi(carpeta_datos)
        if r is None:
            return
        fila = db.registrar_auditoria(
            "software_actualizado", usuario=str(r.get("usuario") or "sistema"),
            entidad=entidad, valor_anterior=str(r.get("version_anterior") or ""),
            valor_nuevo=version_actual,
            detalle={"metodo": "paquete", "resultado": str(r.get("resultado") or ""),
                     "version_pedida": r.get("version_nueva"),
                     "aplicada": version_actual == r.get("version_nueva"),
                     "motivo": r.get("motivo") or None, "fecha": r.get("fecha")})
    except Exception:
        log.exception("No se pudo registrar el resultado de la actualización silenciosa")
        return
    if not fila:
        log.warning("Resultado de la actualización silenciosa sin fila en audit_log; se "
                    "reintenta en el siguiente arranque")
        return
    log.warning("Actualización silenciosa: %s (%s -> %s, vigente %s)", r.get("resultado"),
                r.get("version_anterior"), r.get("version_nueva"), version_actual)
    consumir_resultado_asi(carpeta_datos)
