# autoclave/core/runtime/actualizacion.py
#
# Actualización del software desde una USB (ACT, 2-dic). Funciones puras y de
# archivo, sin FastAPI ni Qt; las usan la ruta del backend
# (backend/rutas/actualizacion.py), el lanzador (exe_unico.py) y el arranque
# del backend (BackendContext.registrar_resultado_actualizacion).
#
# Flujo:
#   1. Opciones › Opciones avanzadas › Actualizar software (solo ingeniero)
#      lista los `Autoclave_Setup_<versión>.exe` de la raíz de cada USB
#      (`candidatos_en`). Cada uno exige su línea en el `SHA256SUMS.txt` de la
#      misma raíz (el que deja tools/entrega/compilar_entrega.py en usb/).
#   2. POST /system/update (contraseña del ingeniero): `preparar_copia` verifica
#      la suma en la USB, copia el Setup al disco local (fuera de la carpeta de
#      datos: la «Instalación limpia» del Setup la aparta entera) y verifica la
#      copia; `escribir_pedido` deja datos/actualizacion/pedido.json; luego el
#      cierre ordenado de «Reiniciar software» con CODIGO_ACTUALIZAR.
#   3. El lanzador, al ver ese código, cierra las pantallas, lee el pedido
#      (`tomar_pedido`: lo pasa a ultima.json), vuelve a comprobar la suma de
#      la copia y deja un proceso de PowerShell (`comando_espera`) que espera
#      a que el lanzador y el backend terminen, abre el Setup con su asistente
#      (Windows pide la confirmación de administrador) y, al cerrarse el Setup
#      (instalado, cancelado o rechazado), vuelve a abrir Autoclave.
#   4. El backend siguiente registra `software_actualizado` en la bitácora con
#      la versión anterior, la pedida y la que quedó (`aplicada`).
#
# El Setup se ejecuta con su asistente normal (no silencioso): las mismas
# páginas y opciones de siempre (Actualizar / Instalación limpia / Reparar).

from __future__ import annotations

import base64
import logging
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from autoclave import _version as ver
from autoclave.core.runtime import firma_actualizacion as firma

logger = logging.getLogger(__name__)

PATRON_SETUP = re.compile(
    r"^Autoclave_Setup_(\d+\.\d+\.\d+(?:-(?:alpha|beta|rc)\.\d+)?)\.exe$", re.IGNORECASE)
ARCHIVO_SUMAS = "SHA256SUMS.txt"
SUBCARPETA_DATOS = "actualizacion"
NOMBRE_PEDIDO = "pedido.json"
NOMBRE_ULTIMA = "ultima.json"
SUBCARPETA_COPIA = "Especifika_actualizacion"
NOMBRE_LOG_ESPERA = "actualizacion.log"
# Un Setup real pesa unos cientos de MB; más de esto no es una entrega
TAMANO_MAXIMO = 2 * 1024 ** 3
# Espacio libre exigido en el disco local además del tamaño del Setup
MARGEN_ESPACIO = 200 * 1024 ** 2
# Tope de espera del proceso de PowerShell por el lanzador y el backend
TOPE_ESPERA_PROCESOS_S = 60

_RANGO_ETAPA = {"alpha": 1, "beta": 2, "rc": 3, None: 4}
_PATRON_SUMA = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$")


class ErrorActualizacion(Exception):
    """`codigo` va a la API (409/422) y al texto de la pantalla."""

    def __init__(self, codigo: str, detalle: str = ""):
        super().__init__(f"{codigo}: {detalle}" if detalle else codigo)
        self.codigo = codigo
        self.detalle = detalle


# ── versiones ───────────────────────────────────────────────────────────────

def clave_orden(semver: str) -> tuple:
    """Clave de orden de una versión del esquema 1.0.0[-etapa.N] (la final va
    después de rc). ValueError si no es del esquema."""
    mayor, menor, parche, etapa, n = ver.partes_semver(semver)
    return (mayor, menor, parche, _RANGO_ETAPA[etapa], n or 0)


def relacion(candidata: str, instalada: str) -> str:
    """"nueva", "igual" o "anterior" respecto de la instalada."""
    a, b = clave_orden(candidata), clave_orden(instalada)
    return "nueva" if a > b else ("igual" if a == b else "anterior")


def version_de_nombre(nombre: str) -> str | None:
    m = PATRON_SETUP.match(nombre or "")
    if not m:
        return None
    try:
        ver.partes_semver(m.group(1))
    except ValueError:
        return None
    return m.group(1)


# ── sumas ───────────────────────────────────────────────────────────────────

def leer_sumas(texto: str) -> dict[str, str]:
    """Líneas `<sha256> *<archivo>` (formato de sha256sum y de compilar_entrega)
    → {nombre en minúsculas: suma en minúsculas}. Las líneas que no cumplen se
    ignoran; un nombre repetido con sumas distintas queda fuera (ambiguo)."""
    sumas: dict[str, str] = {}
    ambiguos: set[str] = set()
    for linea in (texto or "").splitlines():
        m = _PATRON_SUMA.match(linea.strip().lstrip("\ufeff"))
        if not m:
            continue
        nombre = m.group(2).strip().replace("\\", "/").split("/")[-1].lower()
        suma = m.group(1).lower()
        if nombre in sumas and sumas[nombre] != suma:
            ambiguos.add(nombre)
        sumas[nombre] = suma
    for nombre in ambiguos:
        sumas.pop(nombre, None)
    return sumas


def sumas_de_carpeta(carpeta: Path) -> dict[str, str]:
    """Sumas SIN comprobar la firma (solo informativo); para instalar se usa
    `sumas_firmadas`."""
    try:
        texto = (Path(carpeta) / ARCHIVO_SUMAS).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    return leer_sumas(texto)


def sumas_firmadas(carpeta: Path, clave=None) -> tuple[dict[str, str], str | None]:
    """Sumas de `carpeta` solo si su SHA256SUMS.txt trae la firma de Especifika
    (SHA256SUMS.txt.firma, verificada con la clave pública del programa).
    Devuelve (sumas, None) o ({}, motivo): `sin_clave` (programa sin clave
    pública), `sin_suma` (no hay SHA256SUMS.txt), `sin_firma` o
    `firma_invalida`. Nunca lanza."""
    clave = firma.clave_publica() if clave is None else clave
    if clave is None:
        return {}, "sin_clave"
    try:
        crudo = (Path(carpeta) / ARCHIVO_SUMAS).read_bytes()
    except OSError:
        return {}, "sin_suma"
    try:
        texto_firma = (Path(carpeta) / firma.ARCHIVO_FIRMA).read_text(encoding="ascii")
    except (OSError, ValueError):
        return {}, "sin_firma"
    if not firma.firma_valida(crudo, texto_firma, clave):
        return {}, "firma_invalida"
    return leer_sumas(crudo.decode("utf-8", errors="replace")), None


def sha256_archivo(ruta: Path, bloque: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        while True:
            trozo = f.read(bloque)
            if not trozo:
                break
            h.update(trozo)
    return h.hexdigest()


# ── candidatos en una USB ───────────────────────────────────────────────────

def candidatos_en(raiz: Path, instalada: str, clave=None) -> list[dict]:
    """Setups en la raíz de `raiz` (sin subcarpetas). No calcula sumas (sería
    lento en la USB): solo mira si la entrega trae la línea. Nunca lanza.

    Cada uno: {archivo, version, relacion, tamano_bytes, con_suma, motivo},
    con `motivo` None si se puede instalar, o "version_anterior", "sin_clave",
    "sin_firma", "firma_invalida", "sin_suma", "demasiado_grande"."""
    raiz = Path(raiz)
    try:
        nombres = sorted(p.name for p in raiz.iterdir() if p.is_file())
    except OSError:
        return []
    sumas, motivo_firma = sumas_firmadas(raiz, clave)
    if motivo_firma == "sin_suma":
        motivo_firma = None          # sin SHA256SUMS.txt: cada Setup dice sin_suma
    salida = []
    for nombre in nombres:
        version = version_de_nombre(nombre)
        if version is None:
            continue
        try:
            tamano = (raiz / nombre).stat().st_size
            rel = relacion(version, instalada)
        except (OSError, ValueError):
            continue
        con_suma = nombre.lower() in sumas
        motivo = None
        if rel == "anterior":
            motivo = "version_anterior"
        elif motivo_firma:
            motivo = motivo_firma
        elif not con_suma:
            motivo = "sin_suma"
        elif tamano > TAMANO_MAXIMO or tamano <= 0:
            motivo = "demasiado_grande"
        salida.append({"archivo": nombre, "version": version, "relacion": rel,
                       "tamano_bytes": tamano, "con_suma": con_suma, "motivo": motivo})
    # la más nueva primero
    salida.sort(key=lambda c: clave_orden(c["version"]), reverse=True)
    return salida


def validar_candidato(raiz: Path, archivo: str, instalada: str,
                      clave=None) -> tuple[Path, str, str]:
    """Comprueba un Setup elegido (nombre en la raíz, versión no anterior,
    línea en las sumas). Devuelve (ruta, versión, suma esperada) o lanza
    ErrorActualizacion."""
    if not archivo or Path(archivo).name != archivo or "/" in archivo or "\\" in archivo:
        raise ErrorActualizacion("archivo_invalido", archivo or "")
    version = version_de_nombre(archivo)
    if version is None:
        raise ErrorActualizacion("archivo_invalido", archivo)
    ruta = Path(raiz) / archivo
    if not ruta.is_file():
        raise ErrorActualizacion("archivo_no_encontrado", archivo)
    if relacion(version, instalada) == "anterior":
        raise ErrorActualizacion("version_anterior", version)
    sumas, motivo_firma = sumas_firmadas(Path(raiz), clave)
    if motivo_firma:
        raise ErrorActualizacion(motivo_firma, archivo)
    suma = sumas.get(archivo.lower())
    if not suma:
        raise ErrorActualizacion("sin_suma", archivo)
    tamano = ruta.stat().st_size
    if tamano > TAMANO_MAXIMO or tamano <= 0:
        raise ErrorActualizacion("demasiado_grande", str(tamano))
    return ruta, version, suma


# ── copia local ─────────────────────────────────────────────────────────────

def carpeta_copia() -> Path:
    """Fuera de la carpeta de datos (la «Instalación limpia» del Setup la
    renombra entera y fallaría con el Setup abierto dentro) y fuera de la
    carpeta del programa (el Setup la reemplaza): la temporal del usuario."""
    return Path(tempfile.gettempdir()) / SUBCARPETA_COPIA


def preparar_copia(origen: Path, suma_esperada: str, destino_dir: Path | None = None,
                   espacio_libre=None) -> Path:
    """Verifica la suma en la USB, copia el Setup a `destino_dir` y verifica la
    copia. Borra antes los Setups de una preparación anterior. Devuelve la
    ruta de la copia o lanza ErrorActualizacion (`suma_no_coincide`,
    `sin_espacio`, `copia_fallida`)."""
    origen = Path(origen)
    destino_dir = Path(destino_dir) if destino_dir is not None else carpeta_copia()
    suma_esperada = (suma_esperada or "").lower()
    try:
        if sha256_archivo(origen) != suma_esperada:
            raise ErrorActualizacion("suma_no_coincide", origen.name)
        tamano = origen.stat().st_size
    except OSError as e:
        raise ErrorActualizacion("copia_fallida", f"{type(e).__name__}: {e}")
    try:
        destino_dir.mkdir(parents=True, exist_ok=True)
        for viejo in [*destino_dir.glob("Autoclave_Setup_*"),
                      destino_dir / ARCHIVO_SUMAS, destino_dir / firma.ARCHIVO_FIRMA]:
            try:
                viejo.unlink()
            except OSError:
                pass
        libre = (espacio_libre or (lambda p: shutil.disk_usage(p).free))(destino_dir)
    except OSError as e:
        raise ErrorActualizacion("copia_fallida", f"{type(e).__name__}: {e}")
    if libre < tamano + MARGEN_ESPACIO:
        raise ErrorActualizacion("sin_espacio", str(libre))
    destino = destino_dir / origen.name
    temporal = destino_dir / (origen.name + ".parcial")
    try:
        shutil.copyfile(origen, temporal)
        if sha256_archivo(temporal) != suma_esperada:
            raise ErrorActualizacion("suma_no_coincide", "copia")
        os.replace(temporal, destino)
        # SAF-02: el lanzador vuelve a verificar la firma con estos dos
        for nombre in (ARCHIVO_SUMAS, firma.ARCHIVO_FIRMA):
            if (origen.parent / nombre).is_file():
                shutil.copyfile(origen.parent / nombre, destino_dir / nombre)
    except OSError as e:
        raise ErrorActualizacion("copia_fallida", f"{type(e).__name__}: {e}")
    finally:
        try:
            temporal.unlink()
        except OSError:
            pass
    return destino


def suma_firmada_de_copia(carpeta: Path, nombre: str, clave=None) -> tuple[str | None, str]:
    """Para el lanzador: suma del Setup `nombre` según el SHA256SUMS.txt firmado
    que `preparar_copia` dejó junto a la copia. (suma, "") o (None, motivo)."""
    sumas, motivo = sumas_firmadas(carpeta, clave)
    if motivo:
        return None, motivo
    suma = sumas.get(nombre.lower())
    return (suma, "") if suma else (None, "sin_suma")


# ── pedido (backend → lanzador → backend siguiente) ─────────────────────────

def carpeta_pedido(datos: Path) -> Path:
    return Path(datos) / SUBCARPETA_DATOS


def _escribir_json(ruta: Path, obj: dict) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(ruta.name + ".tmp")
    temporal.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temporal, ruta)


def _leer_json(ruta: Path) -> dict | None:
    try:
        obj = json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return obj if isinstance(obj, dict) else None


def escribir_pedido(datos: Path, setup: Path, suma: str, version_nueva: str,
                    version_anterior: str, usuario: str, ahora: datetime | None = None) -> dict:
    pedido = {"setup": str(setup), "sha256": suma.lower(), "version_nueva": version_nueva,
              "version_anterior": version_anterior, "usuario": usuario,
              "en": (ahora or datetime.now()).isoformat(timespec="seconds")}
    _escribir_json(carpeta_pedido(datos) / NOMBRE_PEDIDO, pedido)
    return pedido


def borrar_pedido(datos: Path) -> None:
    try:
        (carpeta_pedido(datos) / NOMBRE_PEDIDO).unlink()
    except OSError:
        pass


def pedido_valido(obj) -> bool:
    if not isinstance(obj, dict):
        return False
    if not all(isinstance(obj.get(k), str) and obj.get(k)
               for k in ("setup", "sha256", "version_nueva", "version_anterior")):
        return False
    return re.fullmatch(r"[0-9a-f]{64}", obj["sha256"]) is not None \
        and version_de_nombre(Path(obj["setup"]).name) == obj["version_nueva"]


def tomar_pedido(datos: Path) -> dict | None:
    """Lanzador: lee el pedido y lo pasa a ultima.json (un pedido se usa una
    sola vez aunque el lanzador se caiga después). None sin pedido válido."""
    carpeta = carpeta_pedido(datos)
    ruta = carpeta / NOMBRE_PEDIDO
    pedido = _leer_json(ruta)
    try:
        ruta.unlink()
    except OSError:
        pass
    if not pedido_valido(pedido):
        return None
    try:
        _escribir_json(carpeta / NOMBRE_ULTIMA, {**pedido, "lanzado": False})
    except OSError:
        pass
    return pedido


def marcar_lanzado(datos: Path, pedido: dict, lanzado: bool, motivo: str = "") -> None:
    try:
        _escribir_json(carpeta_pedido(datos) / NOMBRE_ULTIMA,
                       {**pedido, "lanzado": lanzado, **({"motivo": motivo} if motivo else {})})
    except OSError:
        pass


def resultado_pendiente(datos: Path) -> dict | None:
    """Backend al arrancar: lo que falta registrar en la bitácora. Un pedido que
    el lanzador nunca tomó también cuenta (no lanzado). None si no hay nada."""
    carpeta = carpeta_pedido(datos)
    ultima = _leer_json(carpeta / NOMBRE_ULTIMA)
    if pedido_valido(ultima):
        return ultima
    pedido = _leer_json(carpeta / NOMBRE_PEDIDO)
    if pedido_valido(pedido):
        return {**pedido, "lanzado": False, "motivo": "pedido_no_tomado"}
    return None


def marca_setup(datos: Path) -> Path:
    return carpeta_pedido(datos) / NOMBRE_MARCA_SETUP


def _pid_vivo(pid: int) -> bool:
    """Falla cerrada: si no se puede saber, se toma como vivo."""
    try:
        import psutil
        return psutil.pid_exists(int(pid))
    except Exception:
        return True


def setup_pendiente(datos: Path, pid_vivo=None) -> bool:
    """SAF-A1: True si el Setup de una actualización sigue abierto (la marca
    existe y el proceso que la escribió sigue vivo). Una marca ilegible cuenta
    como pendiente; una con el proceso ya terminado se borra. Nunca lanza."""
    ruta = marca_setup(datos)
    try:
        if not ruta.exists():
            return False
        obj = json.loads(ruta.read_text(encoding="utf-8-sig"))
        pid = int(obj["pid"])
    except Exception:
        return True
    if (pid_vivo or _pid_vivo)(pid):
        return True
    try:
        ruta.unlink()
    except OSError:
        pass
    return False


# Setup de Inno en marcha: el .exe y su proceso interno (is-XXXX\<nombre>.tmp)
_PATRON_PROCESO_SETUP = re.compile(r"^autoclave_setup_.*\.(exe|tmp)$", re.IGNORECASE)


def setup_en_ejecucion(procesos=None) -> bool:
    """True si hay un proceso `Autoclave_Setup_*` (abierto a mano desde la USB
    o por la actualización): al instalar cerraría el software, así que no se
    inicia un ciclo. Falla cerrada: un error al listar cuenta como en marcha."""
    try:
        if procesos is None:
            import psutil
            procesos = []
            for proc in psutil.process_iter(["name"]):
                try:
                    procesos.append(proc.info.get("name") or "")
                except Exception:
                    continue
        return any(_PATRON_PROCESO_SETUP.match(str(n or "")) for n in procesos)
    except Exception:
        logger.exception("Actualización: no se pudo listar los procesos")
        return True


def limpiar_resultado(datos: Path) -> None:
    carpeta = carpeta_pedido(datos)
    for nombre in (NOMBRE_ULTIMA, NOMBRE_PEDIDO):
        try:
            (carpeta / nombre).unlink()
        except OSError:
            pass


# ── proceso de espera (PowerShell, fuera de la carpeta del programa) ────────
#
# Revisión de seguridad (SAF-04): el script es FIJO; rutas, argumentos, PID y
# suma le llegan por variables de entorno del proceso (nunca interpoladas en
# el texto, así una comilla tipográfica o un corchete en una ruta no rompe el
# script). SAF-02: vuelve a verificar la suma justo antes de abrir el Setup.
# SAF-03: escribe una señal de vida al empezar (el lanzador la espera) y, si
# tras el Setup ya no existe el ejecutable (se eligió Desinstalar), espera al
# desinstalador y no vuelve a abrir Autoclave.

VARIABLES_ESPERA = ("ACT_SETUP", "ACT_SHA256", "ACT_EXE", "ACT_ARGS", "ACT_CWD", "ACT_PIDS",
                    "ACT_LOG", "ACT_VIVO", "ACT_TOPE_S", "ACT_TOPE_SETUP_S", "ACT_TOPE_DES_S",
                    "ACT_MARCA")
NOMBRE_VIVO = "espera_viva.txt"
# Marca «Setup abierto» (SAF-A1, segunda revisión): la escribe el script antes
# de volver a abrir Autoclave tras el tope y la borra al cerrarse el Setup.
# Mientras exista con su proceso vivo, POST /cycle/start se rechaza
# (`actualizacion_pendiente`): el Setup podría cerrar Autoclave a mitad de un
# ciclo si alguien termina el asistente.
NOMBRE_MARCA_SETUP = "setup_abierto.json"
# Tope (pedido de Cristian Cubides, 2-dic; valor DECISIÓN SIN CONFIRMAR): si la
# confirmación de administrador o el asistente siguen abiertos pasado este
# tiempo, Autoclave vuelve a abrir (el módulo E/S tenía todas las salidas
# apagadas), sin ciclos mientras el Setup siga abierto. El script sigue
# esperando al Setup sin límite (SAF-M2) y lo vuelve a abrir al cerrarse.
TOPE_SETUP_S = 600
# Tope del desinstalador (lo abre el Setup sin esperarlo) antes de decidir
TOPE_DESINSTALADOR_S = 900

SCRIPT_ESPERA = r"""
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
$v = @{}
foreach ($n in @('ACT_SETUP','ACT_SHA256','ACT_EXE','ACT_ARGS','ACT_CWD','ACT_PIDS','ACT_LOG','ACT_VIVO','ACT_TOPE_S','ACT_TOPE_SETUP_S','ACT_TOPE_DES_S','ACT_MARCA')) {
  $v[$n] = [Environment]::GetEnvironmentVariable($n, 'Process')
  [Environment]::SetEnvironmentVariable($n, $null, 'Process')
}
function L($m) { try { Add-Content -LiteralPath $v['ACT_LOG'] -Encoding UTF8 -Value ((Get-Date -Format 's') + ' ' + $m) } catch {} }
function AbrirAutoclave {
  if (-not (Test-Path -LiteralPath $v['ACT_EXE'])) { L 'Autoclave no esta instalado: no se abre'; return }
  try {
    # ACT_ARGS ya viene citado para Windows (subprocess.list2cmdline)
    if ($v['ACT_ARGS']) { Start-Process -FilePath $v['ACT_EXE'] -ArgumentList $v['ACT_ARGS'] -WorkingDirectory $v['ACT_CWD'] -ErrorAction Stop }
    else { Start-Process -FilePath $v['ACT_EXE'] -WorkingDirectory $v['ACT_CWD'] -ErrorAction Stop }
    L 'Autoclave abierto de nuevo'
  } catch { L ('No se pudo volver a abrir Autoclave: ' + $_ + '. Apague y encienda el equipo') }
}
function QuitarMarca { if ($v['ACT_MARCA']) { try { Remove-Item -LiteralPath $v['ACT_MARCA'] -Force -ErrorAction Stop } catch {} } }
try { Set-Content -LiteralPath $v['ACT_VIVO'] -Value $PID -Encoding ASCII -ErrorAction Stop } catch {}
L 'Actualizacion: esperando a que Autoclave termine'
$tope = [int]$v['ACT_TOPE_S']
$pids = @($v['ACT_PIDS'] -split ',' | Where-Object { $_ -match '^\d+$' } | ForEach-Object { [int]$_ })
foreach ($id in $pids) { try { Wait-Process -Id $id -Timeout $tope -ErrorAction SilentlyContinue } catch {} }
$vivos = @($pids | Where-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue })
$setup = $v['ACT_SETUP']
$ok = $false
$fs = $null
if ($vivos.Count -gt 0) {
  L ('Autoclave no termino a tiempo (PID ' + ($vivos -join ',') + '): no se abre el Setup')
} else {
  try {
    # SAF-M1: abierto sin permitir escribir, renombrar ni borrar hasta que el
    # Setup termine; la suma se calcula sobre ese mismo archivo
    $fs = [System.IO.File]::Open($setup, 'Open', 'Read', 'Read')
    $ok = ((Get-FileHash -InputStream $fs -Algorithm SHA256 -ErrorAction Stop).Hash.ToLower() -eq $v['ACT_SHA256'])
  } catch { $ok = $false }
}
if ($ok) {
  L ('Abriendo el Setup: ' + $setup)
  $job = Start-Job -ArgumentList $setup -ScriptBlock {
    param($s)
    $p = Start-Process -FilePath $s -PassThru -Wait -ErrorAction Stop
    $p.ExitCode
  }
  if (-not (Wait-Job -Job $job -Timeout ([int]$v['ACT_TOPE_SETUP_S']))) {
    L 'Tope: la confirmacion o el asistente siguen abiertos; se vuelve a abrir Autoclave sin ciclos hasta que se cierren'
    if ($v['ACT_MARCA']) { try { Set-Content -LiteralPath $v['ACT_MARCA'] -Value ('{"pid": ' + $PID + '}') -Encoding ASCII -ErrorAction Stop } catch { L ('No se pudo escribir la marca: ' + $_) } }
    AbrirAutoclave
    Wait-Job -Job $job | Out-Null
  }
  if ($job.State -eq 'Completed') {
    try { $r = Receive-Job -Job $job -ErrorAction Stop; L ('Setup cerrado, codigo ' + $r) }
    catch { L ('No se pudo abrir el Setup o se rechazo la confirmacion: ' + $_) }
  } else {
    $err = $job.ChildJobs[0].JobStateInfo.Reason
    L ('No se pudo abrir el Setup o se rechazo la confirmacion: ' + $err)
  }
  try { Remove-Job -Job $job -Force } catch {}
} elseif ($vivos.Count -eq 0) { L 'La copia del Setup no coincide con su suma: no se abre' }
if ($fs) { try { $fs.Dispose() } catch {} }
QuitarMarca
try { Remove-Item -LiteralPath $setup -Force -ErrorAction Stop } catch {}
$exe = $v['ACT_EXE']
$fin = (Get-Date).AddSeconds([int]$v['ACT_TOPE_DES_S'])
while (-not (Test-Path -LiteralPath $exe) -and (Get-Date) -lt $fin) {
  $des = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -like 'unins*' -or $_.ProcessName -like '_iu*' })
  if ($des.Count -eq 0) { break }
  Start-Sleep -Seconds 2
}
if (-not (Test-Path -LiteralPath $exe)) { L 'Autoclave ya no esta instalado (Desinstalar): no se vuelve a abrir'; exit 0 }
Start-Sleep -Seconds 2
# Tras el tope Autoclave ya pudo quedar abierto: un segundo lanzador ve la
# instancia unica y termina sin abrir nada
AbrirAutoclave
"""


def ruta_apta(ruta) -> bool:
    """Start-Process -FilePath trata `[` y `]` como comodines: una ruta así no
    se usa (el lanzador relanza sin actualizar)."""
    return "[" not in str(ruta) and "]" not in str(ruta)


def entorno_espera(setup: Path, sha256: str, relanzar: list[str], cwd: str, pids, log: Path,
                   vivo: Path, tope_s: int = TOPE_ESPERA_PROCESOS_S,
                   tope_setup_s: int = TOPE_SETUP_S, tope_des_s: int = TOPE_DESINSTALADOR_S,
                   marca: Path | None = None) -> dict[str, str]:
    """Variables que el script lee (y borra de su proceso antes de abrir nada)."""
    exe, *args = relanzar
    return {"ACT_SETUP": str(setup), "ACT_SHA256": sha256.lower(), "ACT_EXE": str(exe),
            "ACT_ARGS": subprocess.list2cmdline([str(a) for a in args]), "ACT_CWD": str(cwd),
            "ACT_PIDS": ",".join(str(int(p)) for p in pids if p),
            "ACT_LOG": str(log), "ACT_VIVO": str(vivo), "ACT_TOPE_S": str(int(tope_s)),
            "ACT_TOPE_SETUP_S": str(int(tope_setup_s)), "ACT_TOPE_DES_S": str(int(tope_des_s)),
            "ACT_MARCA": str(marca) if marca is not None else ""}


def ruta_powershell(entorno=os.environ) -> str:
    raiz = entorno.get("SystemRoot") or entorno.get("SYSTEMROOT") or r"C:\Windows"
    return os.path.join(raiz, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")


def comando_espera(entorno=os.environ) -> list[str]:
    """Línea de comandos del proceso de espera: el script fijo, codificado (sin
    archivo .ps1 que alguien pueda cambiar)."""
    codificado = base64.b64encode(SCRIPT_ESPERA.encode("utf-16-le")).decode("ascii")
    return [ruta_powershell(entorno), "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
            "Bypass", "-WindowStyle", "Hidden", "-EncodedCommand", codificado]


# ── bitácora del arranque siguiente ─────────────────────────────────────────

def registrar_resultado(db, datos: Path, version_actual: str | None = None,
                        entidad: str = "/system/update") -> None:
    """Arranque del backend: una fila `software_actualizado` por la actualización
    pedida en el arranque anterior (versión anterior, pedida y la que quedó).
    Si la fila no se escribe (base no lista, instalación sin terminar) el
    archivo se conserva para el arranque siguiente. Nunca lanza."""
    datos = Path(datos)
    version_actual = version_actual or ver.VERSION_SEMVER
    try:
        pendiente = resultado_pendiente(datos)
        if pendiente is None:
            return
        aplicada = version_actual == pendiente["version_nueva"]
        fila = db.registrar_auditoria(
            "software_actualizado", usuario=str(pendiente.get("usuario") or "sistema"),
            entidad=entidad, valor_anterior=pendiente["version_anterior"],
            valor_nuevo=version_actual,
            detalle={"version_pedida": pendiente["version_nueva"], "aplicada": aplicada,
                     "setup_abierto": pendiente.get("lanzado") is True,
                     "motivo": pendiente.get("motivo") or None, "pedido_en": pendiente.get("en")})
    except Exception:
        logger.exception("No se pudo registrar el resultado de la actualización")
        return
    if not fila:
        logger.warning("Resultado de la actualización sin fila en audit_log; se reintenta "
                       "en el siguiente arranque")
        return
    if aplicada:
        logger.warning("Actualización aplicada: %s -> %s", pendiente["version_anterior"],
                       version_actual)
    else:
        logger.error("La actualización a %s no se aplicó (versión vigente %s)",
                     pendiente["version_nueva"], version_actual)
    limpiar_resultado(datos)
