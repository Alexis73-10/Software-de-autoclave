# tools/entrega/compilar_entrega.py
"""Entrega de una versión (alpha, beta, rc o final) en un solo comando (etapa VER, §2).

    python tools/entrega/compilar_entrega.py [--etapa alpha|beta|rc|final] [--base X.Y.Z]
        [--con-generador] [--python-compilacion RUTA] [--iscc RUTA]
        [--sin-suite-serie] [--sin-suite]

`--etapa` (defecto alpha) y `--base` (defecto 1.0.0, A-08): alpha, beta y rc dan
`<base>-<etapa>.N`; `final` da `<base>` (etiqueta `v<base>`, AppVerNum <base>.9000).
La versión nueva debe ser MAYOR que toda entrega ya etiquetada (no se puede
entregar una alpha después de una beta: el Setup no actualizaría).

Desde `dev` con el árbol limpio:
  1. N = mayor etiqueta v<base>-<etapa>.K + 1 (D-VER-3; la versión final no lleva
     N) y se escribe `_version.py`;
  2. commit `chore(ver): <versión>` (con la entrada de HISTORIAL_VERSIONES.md);
  3. compila Autoclave, AutoclaveBackend y AutoclaveSettings.spec (y el
     generador con --con-generador), con `_build_info.py` de entrega;
  4. tools/verificar_entrega_neutra.py dist/Autoclave;
  5. el .exe compilado reporta la versión (`--escribir-version`: escribe la
     versión en un JSON y sale sin abrir el enlace de E/S ni ninguna ventana);
  6. Inno Setup -> Autoclave_Setup_<versión>.exe (AppVerNum, §2.3);
  7. carpeta entrega/v<versión>_<AAAA-MM-DD>/ (zip, Setup, LEEME,
     SHA256SUMS.txt, manifiesto, entorno_build.txt, usb/);
  8. etiqueta anotada v<versión> sobre el commit del paso 2.
Si falla un paso de 3 a 8, el commit del paso 2 se deshace (`git reset --keep`),
no queda etiqueta y N no se consume. No hace push: imprime el comando.

El avance se imprime como `[ 42%] paso` y queda en
`build/progreso_compilacion.json` (ver `progreso.py`).

Salidas: 0 entrega hecha; 1 falló un paso (deshecho); 2 verificaciones previas
no superadas (nada tocado)."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[1]
sys.path.insert(0, str(AQUI))
sys.path.insert(0, str(RAIZ / "src"))
import info_compilacion as ic  # noqa: E402
import firma_actualizacion as firma_act  # noqa: E402
from progreso import PROGRESO, fraccion_pytest  # noqa: E402
from autoclave import _version as ver  # noqa: E402

RAMA = "dev"
SPECS = ("Autoclave", "AutoclaveBackend", "AutoclaveSettings")
ARCHIVO_VERSION = Path("src") / "autoclave" / "_version.py"
HISTORIAL = Path("docs") / "versiones" / "HISTORIAL_VERSIONES.md"
LEEME = Path("docs") / "instalacion" / "LEEME_INSTALACION.md"
ISS = Path("tools") / "instalador" / "autoclave.iss"
# Entrega anterior a este esquema: la compilación I (K13)
ETIQUETA_PREVIA_AL_ESQUEMA = "inst-2026-10-24-i"
_NUM_ETAPA = {"alpha": 1, "beta": 2, "rc": 3}
ETAPAS_ENTREGA = ("alpha", "beta", "rc", "final")
BASE_DEFECTO = "1.0.0"
_BASE = re.compile(r"^\d+\.\d+\.\d+$")
_ETIQUETA_VERSION = re.compile(r"^v(\d+)\.(\d+)\.(\d+)(?:-(alpha|beta|rc)\.(\d+))?$")
_RANGO_ETAPA = {"alpha": 1, "beta": 2, "rc": 3, None: 9}   # la final va después de rc
N_MAXIMO = 999


class FalloPaso(Exception):
    """Un paso de 3 a 8 no se cumplió: se deshace la entrega."""


# ── cálculos puros ──────────────────────────────────────────────────────────

def _clave_etiqueta(etiqueta):
    """`v1.0.0-beta.2` -> (1, 0, 0, 2, 2); None si no es una etiqueta de versión.
    Orden: base, luego alpha < beta < rc < final, luego N."""
    m = _ETIQUETA_VERSION.match(str(etiqueta).strip())
    if not m:
        return None
    mayor, menor, parche, etapa, n = m.groups()
    return (int(mayor), int(menor), int(parche), _RANGO_ETAPA[etapa], int(n or 0))


def calcular_n(etiquetas, etapa: str = "alpha", base: str = BASE_DEFECTO) -> int:
    """D-VER-3: mayor v<base>-<etapa>.K + 1 en orden numérico; 1 si no hay.
    Las demás (inst-*, archivo/*, otras etapas u otras bases) no cuentan."""
    if etapa not in _NUM_ETAPA:
        raise ValueError(f"Etapa sin N: {etapa!r} (alpha, beta o rc)")
    patron = re.compile(rf"^v{re.escape(base)}-{etapa}\.(\d+)$")
    numeros = [int(m.group(1)) for e in etiquetas if (m := patron.match(str(e).strip()))]
    return max(numeros, default=0) + 1


def calcular_semver(etiquetas, etapa: str = "alpha", base: str = BASE_DEFECTO) -> str:
    """Versión que sigue: `<base>-<etapa>.N`, o `<base>` con la etapa final (A-08)."""
    if etapa not in ETAPAS_ENTREGA:
        raise ValueError(f"Etapa fuera de {ETAPAS_ENTREGA}: {etapa!r}")
    if not _BASE.match(base or ""):
        raise ValueError(f"Base fuera del esquema X.Y.Z: {base!r}")
    if etapa == "final":
        return base
    return f"{base}-{etapa}.{calcular_n(etiquetas, etapa, base)}"


def ultima_entrega(etiquetas) -> str | None:
    """La etiqueta de versión más alta ya existente (la entrega anterior), o None."""
    claves = [(c, str(e).strip()) for e in etiquetas if (c := _clave_etiqueta(e))]
    return max(claves)[1] if claves else None


def validar_orden(etiquetas, semver: str) -> None:
    """A-08: la versión nueva debe superar a toda etiqueta de versión existente
    (si no, el Setup no actualizaría un equipo ya instalado, o la etiqueta ya existe)."""
    nueva = _clave_etiqueta(f"v{semver}")
    if nueva is None:
        raise ValueError(f"Versión fuera del esquema: {semver!r}")
    ultima = ultima_entrega(etiquetas)
    if ultima is not None and _clave_etiqueta(ultima) >= nueva:
        raise ValueError(f"No se puede entregar {semver}: ya existe {ultima}, que es igual o "
                         "posterior (cada entrega debe ser mayor que la anterior)")


def planificar(etiquetas, etapa: str = "alpha", base: str = BASE_DEFECTO) -> tuple[str, str]:
    """(semver, AppVerNum) de la próxima entrega; ValueError si no es válida.
    No toca nada: se usa antes de las verificaciones previas y de la secuencia."""
    semver = calcular_semver(etiquetas, etapa, base)
    validar_orden(etiquetas, semver)
    return semver, app_ver_num(semver)


def app_ver_num(semver: str) -> str:
    """§2.3: cuarto campo = etapa × 1000 + N (alpha 1, beta 2, rc 3); final = 9000."""
    mayor, menor, parche, etapa, n = ver.partes_semver(semver)
    if etapa is None:
        return f"{mayor}.{menor}.{parche}.9000"
    if not 1 <= n <= N_MAXIMO:
        raise ValueError(f"N fuera de 1..{N_MAXIMO}: {semver}")
    return f"{mayor}.{menor}.{parche}.{_NUM_ETAPA[etapa] * 1000 + n}"


def reescribir_version(texto: str, semver: str) -> str:
    """Cambia solo las dos asignaciones de `_version.py`."""
    nuevo, n1 = re.subn(r'^__version__ = "[^"]*"$', f'__version__ = "{ver.semver_a_pep440(semver)}"',
                        texto, count=1, flags=re.M)
    nuevo, n2 = re.subn(r'^VERSION_SEMVER = "[^"]*"$', f'VERSION_SEMVER = "{semver}"',
                        nuevo, count=1, flags=re.M)
    if (n1, n2) != (1, 1):
        raise ValueError("_version.py no tiene las líneas __version__ / VERSION_SEMVER esperadas")
    return nuevo


def entrada_historial(semver: str, fecha: str, base: str, num: str, anterior: str | None,
                      commits: list[str]) -> str:
    lineas = [f"## {semver} — {fecha}", "",
              f"- Etiqueta: `v{semver}` (commit `chore(ver): {semver}`, sobre `{base}`)",
              f"- AppVerNum: `{num}`",
              f"- SHA-256 del Setup y del zip: en el mensaje de la etiqueta y en "
              f"`entrega/v{semver}_{fecha}/SHA256SUMS.txt` (solo existen después de compilar)",
              f"- Commits desde `{anterior}`:" if anterior else "- Commits: (sin entrega anterior)"]
    lineas += [f"  - {c}" for c in commits] or ["  - (ninguno)"]
    return "\n".join(lineas) + "\n\n"


MARCA_ENTRADAS = "<!-- entradas:"


def agregar_al_historial(texto: str, entrada: str) -> str:
    """La entrada más nueva va primero, justo debajo de la línea de la marca."""
    i = texto.find(MARCA_ENTRADAS)
    if i < 0:
        raise ValueError(f"{HISTORIAL} no tiene la línea «{MARCA_ENTRADAS} ...»")
    fin = texto.find("\n", i)
    fin = len(texto) if fin < 0 else fin + 1
    return texto[:fin] + "\n" + entrada + texto[fin:]


def sha256(ruta: Path) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


# ── verificaciones previas (§2.1) ───────────────────────────────────────────

@dataclass
class Previas:
    errores: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)


def verificaciones_previas(git, correr_suite, existe=os.path.exists, herramientas=()) -> Previas:
    """`git(*args) -> str`; `correr_suite() -> (ok, detalle)`; `herramientas`:
    [(nombre, ruta)] que deben existir. Nada de esto modifica el repositorio."""
    p = Previas()
    rama = git("rev-parse", "--abbrev-ref", "HEAD").strip()
    if rama != RAMA:
        p.errores.append(f"La rama actual es '{rama}': la entrega se hace desde '{RAMA}' (D-VER-4)")
    cambiados, sin_versionar_producto, sin_versionar_otros = ic.estado_arbol(
        git("status", "--porcelain", "--untracked-files=all"))
    if cambiados:
        p.errores.append("Archivos versionados modificados o en el índice: " + ", ".join(cambiados))
    if sin_versionar_producto:
        p.errores.append("Archivos sin versionar en carpetas del producto "
                         f"({', '.join(ic.CARPETAS_PRODUCTO)}): " + ", ".join(sin_versionar_producto))
    if sin_versionar_otros:
        p.avisos.append(f"{len(sin_versionar_otros)} archivo(s) sin versionar fuera del producto "
                        "(no bloquean): " + ", ".join(sin_versionar_otros[:20])
                        + (" ..." if len(sin_versionar_otros) > 20 else ""))
    try:
        local = git("rev-parse", RAMA).strip()
        remota = git("rev-parse", f"origin/{RAMA}").strip()
        if local != remota:
            p.avisos.append(f"'{RAMA}' local ({local[:7]}) no coincide con 'origin/{RAMA}' "
                            f"({remota[:7]}) según la última consulta al remoto")
    except RuntimeError as e:
        p.avisos.append(f"No se pudo comparar con origin/{RAMA}: {e}")
    for nombre, ruta in herramientas:
        if not ruta or not existe(ruta):
            p.errores.append(f"No se encuentra {nombre}: {ruta}")
    if not p.errores:   # la suite tarda: solo si lo demás está bien
        ok, detalle = correr_suite()
        if not ok:
            p.errores.append(f"La suite no está en verde: {detalle}")
    return p


def correr_suite_real(python: str, raiz: Path, reintentar_en_serie: bool = True):
    """Misma invocación que las tandas (`pytest tests -n auto`). Las rojas se
    repiten en serie (`--lf`); verde solo si en serie pasan todas."""
    PROGRESO.empezar("suite", "Suite de pruebas")

    def avance(linea):
        f = fraccion_pytest(linea)
        if f is not None:
            PROGRESO.avanzar(f)

    r = _ejecutar([python, "-m", "pytest", "tests", "-n", "auto", "-q"], raiz, avance,
                  dict(os.environ, PYTHONUNBUFFERED="1"))
    resumen = (r.stdout.strip().splitlines() or ["(sin salida)"])[-1]
    print(f"   suite en paralelo: {resumen}")
    if r.returncode == 0:
        return True, resumen
    if not reintentar_en_serie:
        return False, resumen
    s = subprocess.run([python, "-m", "pytest", "tests", "--lf", "-q"], cwd=str(raiz),
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    serie = (s.stdout.strip().splitlines() or ["(sin salida)"])[-1]
    print(f"   rojas repetidas en serie: {serie}")
    return s.returncode == 0, f"en paralelo: {resumen}; en serie: {serie}"


# ── contexto y pasos 3 a 8 ──────────────────────────────────────────────────

@dataclass
class Contexto:
    raiz: Path
    semver: str
    num: str
    fecha: str
    python_compilacion: str
    iscc: str
    con_generador: bool = False
    commit: str = ""
    carpeta: Path | None = None
    sumas: dict = field(default_factory=dict)
    # ASI (9-dic): el paquete de actualización silenciosa de usb/
    paquete_requiere_setup: bool = False
    paquete_version_minima: str | None = None

    @property
    def etiqueta(self) -> str:
        return f"v{self.semver}"


def _ejecutar(cmd, cwd, en_linea, entorno=None):
    """Como `subprocess.run` capturando la salida (stderr junto con stdout), pero
    entrega cada línea a `en_linea` mientras el proceso corre."""
    lineas = []
    with subprocess.Popen([str(c) for c in cmd], cwd=str(cwd), env=entorno,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace") as p:
        try:
            for linea in p.stdout:
                lineas.append(linea)
                en_linea(linea)
        except BaseException:
            p.kill()
            raise
    return subprocess.CompletedProcess(p.args, p.returncode, "".join(lineas), "")


def _correr(cmd, cwd, entorno=None, timeout=None, registro: Path | None = None, en_linea=None):
    if en_linea is None:
        r = subprocess.run([str(c) for c in cmd], cwd=str(cwd), env=entorno, timeout=timeout,
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    else:
        r = _ejecutar(cmd, cwd, en_linea, entorno)
    if registro is not None:
        registro.parent.mkdir(parents=True, exist_ok=True)
        registro.write_text(f"$ {' '.join(map(str, cmd))}\n{r.stdout}\n{r.stderr}", encoding="utf-8")
    if r.returncode != 0:
        cola = "\n".join((r.stdout + r.stderr).strip().splitlines()[-15:])
        raise FalloPaso(f"{Path(str(cmd[0])).name} salió con {r.returncode}:\n{cola}")
    return r


def _lineas_previas(registro: Path) -> int:
    """Líneas del registro de la compilación anterior: referencia del avance."""
    try:
        return len(registro.read_text(encoding="utf-8", errors="replace").splitlines()) or 250
    except OSError:
        return 250


def _avance_por_lineas(total: int):
    vistas = []

    def en_linea(_linea):
        vistas.append(None)
        PROGRESO.avanzar(len(vistas) / total)
    return en_linea


def paso_compilar(ctx: Contexto) -> None:
    entorno = dict(os.environ, **{ic.VARIABLE_ETIQUETA: ctx.etiqueta})
    registros = ctx.raiz / "build" / "entrega_registros"
    specs = list(SPECS) + (["GeneradorCodigos"] if ctx.con_generador else [])
    for spec in specs:
        print(f"   PyInstaller {spec}.spec ...")
        PROGRESO.empezar(spec, f"Compilando {spec}")
        registro = registros / f"build_{spec}.log"
        _correr([ctx.python_compilacion, "-m", "PyInstaller", "--noconfirm",
                 Path("packaging") / f"{spec}.spec"], ctx.raiz, entorno,
                registro=registro, en_linea=_avance_por_lineas(_lineas_previas(registro)))
    info = (ctx.raiz / ic.ARCHIVO).read_text(encoding="utf-8")
    if f"ETIQUETA = {ctx.etiqueta!r}" not in info or "SUCIO = False" not in info:
        raise FalloPaso(f"_build_info.py no es de entrega limpia:\n{info}")


def paso_verificar_neutra(ctx: Contexto) -> None:
    _correr([ctx.python_compilacion, Path("tools") / "verificar_entrega_neutra.py",
             Path("dist") / "Autoclave"], ctx.raiz)


def paso_verificar_version_exe(ctx: Contexto) -> None:
    exe = ctx.raiz / "dist" / "Autoclave" / "Autoclave.exe"
    with tempfile.TemporaryDirectory() as tmp:
        salida = Path(tmp) / "version.json"
        _correr([exe, "--escribir-version", salida], ctx.raiz, timeout=120)
        if not salida.is_file():
            raise FalloPaso("Autoclave.exe --escribir-version no escribió el archivo")
        datos = json.loads(salida.read_text(encoding="utf-8"))
    comp = datos.get("compilacion") or {}
    if (datos.get("mostrada") != ctx.semver or not datos.get("congelado")
            or comp.get("etiqueta") != ctx.etiqueta
            or not ctx.commit.startswith(comp.get("commit") or "-")):
        raise FalloPaso(f"El .exe no reporta la entrega {ctx.semver} ({ctx.commit[:7]}): {datos}")
    print(f"   el .exe reporta {datos['completa']}")


def paso_setup(ctx: Contexto) -> None:
    ctx.carpeta = ctx.raiz / "entrega" / f"{ctx.etiqueta}_{ctx.fecha}"
    if ctx.carpeta.exists():
        raise FalloPaso(f"Ya existe {ctx.carpeta}")
    ctx.carpeta.mkdir(parents=True)
    shutil.copytree(ctx.raiz / "dist" / "Autoclave", ctx.carpeta / "Autoclave")
    _correr([ctx.iscc, "/Q", f"/DEntrega={ctx.carpeta}", f"/DAppVer={ctx.semver}",
             f"/DAppVerNum={ctx.num}", ISS], ctx.raiz, registro=ctx.carpeta / "iscc.log")
    if not (ctx.carpeta / f"Autoclave_Setup_{ctx.semver}.exe").is_file():
        raise FalloPaso(f"ISCC no dejó Autoclave_Setup_{ctx.semver}.exe")


def _escribir_lf(ruta: Path, texto: str) -> None:
    # con LF, como las sumas de la I: `sha256sum -c` no lee líneas con CRLF
    ruta.write_text(texto, encoding="utf-8", newline="\n")


def _manifiesto(carpeta: Path) -> list[str]:
    base = carpeta.parent
    return [f"{sha256(f)} *{f.relative_to(base).as_posix()}"
            for f in sorted(carpeta.rglob("*"), key=lambda x: x.as_posix()) if f.is_file()]


def paso_carpeta(ctx: Contexto) -> None:
    c = ctx.carpeta
    setup = f"Autoclave_Setup_{ctx.semver}.exe"
    zip_nombre = f"Autoclave_{ctx.etiqueta}.zip"
    with zipfile.ZipFile(c / zip_nombre, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted((c / "Autoclave").rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(c).as_posix())
    with zipfile.ZipFile(c / zip_nombre) as z:
        if z.testzip() is not None:
            raise FalloPaso(f"{zip_nombre} dañado")
    manifiesto = _manifiesto(c / "Autoclave")
    _escribir_lf(c / "MANIFIESTO_CARPETA_Autoclave.sha256", "\n".join(manifiesto) + "\n")
    freeze = _correr([ctx.python_compilacion, "-m", "pip", "freeze"], ctx.raiz).stdout
    pyver = _correr([ctx.python_compilacion, "--version"], ctx.raiz).stdout.strip()
    (c / "entorno_build.txt").write_text(
        f"# {ctx.etiqueta} — {pyver} ({ctx.python_compilacion})\n{freeze}", encoding="utf-8")
    shutil.copy2(ctx.raiz / LEEME, c / "LEEME_INSTALACION.md")
    archivos = [setup, zip_nombre]
    if ctx.con_generador:
        shutil.copy2(ctx.raiz / "dist" / "GeneradorCodigos.exe", c / "GeneradorCodigos.exe")
        archivos.append("GeneradorCodigos.exe")
    archivos.append("Autoclave/Autoclave.exe")
    ctx.sumas = {a: sha256(c / a) for a in archivos}
    _escribir_lf(c / "SHA256SUMS.txt", "".join(f"{h} *{a}\n" for a, h in ctx.sumas.items()))
    usb = c / "usb"
    usb.mkdir()
    shutil.copy2(c / setup, usb / setup)
    lineas_usb = [f"{ctx.sumas[setup]} *{setup}"]
    # ASI (9-dic): paquete de actualización silenciosa (solo Autoclave.exe y
    # _internal, lo mismo que instala el Setup en {app}) y su manifiesto, en
    # las sumas firmadas junto al Setup
    lineas_usb += paso_paquete_actualizacion(ctx, usb)
    _escribir_lf(usb / "SHA256SUMS.txt", "\n".join(lineas_usb) + "\n")
    # ACT: firma de Especifika (el programa no actualiza desde la USB sin ella)
    try:
        firma_act.firmar(usb)
    except firma_act.ErrorFirma as e:
        raise FalloPaso(f"ACT: no se pudo firmar usb/SHA256SUMS.txt: {e}")
    shutil.copy2(c / "LEEME_INSTALACION.md", usb / "LEEME_INSTALACION.md")
    drivers = ctx.raiz / "entrega" / "drivers"
    if drivers.is_dir():
        shutil.copytree(drivers, usb / "drivers")
    else:
        (usb / "drivers").mkdir()
    if sha256(usb / setup) != ctx.sumas[setup]:
        raise FalloPaso("La copia del Setup en usb/ no coincide")


def paso_paquete_actualizacion(ctx: Contexto, usb: Path) -> list[str]:
    """Arma `Autoclave_Actualizacion_<semver>.zip` y su `.json` en usb/ desde
    la carpeta Autoclave de la entrega y devuelve sus líneas de sumas. Lo
    vuelve a abrir y verifica cada archivo antes de firmarlo."""
    from autoclave.core.runtime import paquete_actualizacion as pa
    try:
        z, m = pa.crear_paquete(ctx.carpeta / "Autoclave", ctx.semver, usb,
                                version_minima=ctx.paquete_version_minima,
                                requiere_setup=ctx.paquete_requiere_setup)
        pa.comprobar_paquete(z, m)
    except pa.ErrorPaquete as e:
        raise FalloPaso(f"ASI: paquete de actualización: {e.codigo} {e.detalle or ''}".strip())
    return [f"{sha256(z)} *{z.name}", f"{sha256(m)} *{m.name}"]


# paso -> (clave de progreso, texto); `paso_compilar` informa cada .spec
_PROGRESO_PASOS = {"4 verificar_entrega_neutra": ("verificar", "Verificando entrega neutra"),
                   "5 versión del .exe": ("version", "Verificando la versión del .exe"),
                   "6 Inno Setup": ("setup", "Creando el Setup"),
                   "7 carpeta de entrega": ("carpeta", "Armando la carpeta de entrega")}


def claves_progreso(con_suite: bool, con_generador: bool) -> list[str]:
    specs = list(SPECS) + (["GeneradorCodigos"] if con_generador else [])
    return (["suite"] if con_suite else []) + specs + [
        "verificar", "version", "setup", "carpeta", "etiqueta"]


PASOS = [("3 compilar", paso_compilar),
         ("4 verificar_entrega_neutra", paso_verificar_neutra),
         ("5 versión del .exe", paso_verificar_version_exe),
         ("6 Inno Setup", paso_setup),
         ("7 carpeta de entrega", paso_carpeta)]


def mensaje_etiqueta(ctx: Contexto, commits: list[str]) -> str:
    lineas = [f"Autoclave {ctx.semver}", "",
              f"Fecha: {ctx.fecha}", f"Commit: {ctx.commit}", f"AppVerNum: {ctx.num}", ""]
    lineas += [f"SHA-256 {a}: {h}" for a, h in ctx.sumas.items()]
    lineas += ["", "Commits desde la entrega anterior:"] + ([f"- {c}" for c in commits] or ["- (ninguno)"])
    return "\n".join(lineas) + "\n"


# ── secuencia completa (§2.2) ───────────────────────────────────────────────

def entregar(raiz: Path, python_compilacion: str, iscc: str, con_generador=False, pasos=None,
             git=None, ahora=None, etapa: str = "alpha", base: str = BASE_DEFECTO,
             paquete_requiere_setup: bool = False,
             paquete_version_minima: str | None = None) -> int:
    """Pasos 1 a 10, ya superadas las verificaciones previas."""
    raiz = Path(raiz)
    git = git or (lambda *a: ic.git(raiz, *a))
    pasos = PASOS if pasos is None else pasos
    etiquetas = git("tag", "--list").split()
    semver, num = planificar(etiquetas, etapa, base)   # ValueError (N > 999, orden), antes de tocar nada
    fecha = (ahora or datetime.now()).strftime("%Y-%m-%d")
    base_commit = git("rev-parse", "HEAD").strip()
    anterior = ultima_entrega(etiquetas) or (
        ETIQUETA_PREVIA_AL_ESQUEMA if ETIQUETA_PREVIA_AL_ESQUEMA in etiquetas else None)
    commits = (git("log", "--oneline", "--no-merges", f"{anterior}..HEAD").splitlines()
               if anterior else [])
    print(f"1. versión {semver} (AppVerNum {num}); base {base_commit[:7]}")

    build_info = raiz / ic.ARCHIVO
    build_info_previo = build_info.read_bytes() if build_info.exists() else None

    # 1-2: _version.py + historial, un commit (si algo falla aquí, los dos
    # archivos vuelven a HEAD: el árbol estaba limpio)
    try:
        archivo_version = raiz / ARCHIVO_VERSION
        archivo_version.write_text(
            reescribir_version(archivo_version.read_text(encoding="utf-8"), semver), encoding="utf-8")
        historial = raiz / HISTORIAL
        historial.write_text(agregar_al_historial(
            historial.read_text(encoding="utf-8"),
            entrada_historial(semver, fecha, base_commit[:7], num, anterior, commits)), encoding="utf-8")
        git("add", ARCHIVO_VERSION.as_posix(), HISTORIAL.as_posix())
        git("commit", "-q", "-m", f"chore(ver): {semver}")
    except BaseException:
        git("reset", "-q", "--keep", base_commit)
        git("checkout", "-q", base_commit, "--", ARCHIVO_VERSION.as_posix(), HISTORIAL.as_posix())
        raise
    ctx = Contexto(raiz, semver, num, fecha, python_compilacion, iscc, con_generador,
                   commit=git("rev-parse", "HEAD").strip(),
                   paquete_requiere_setup=paquete_requiere_setup,
                   paquete_version_minima=paquete_version_minima)
    print(f"2. commit {ctx.commit[:7]} chore(ver): {semver}")

    paso_actual = "8 etiqueta"
    try:
        for nombre, funcion in pasos:
            paso_actual = nombre
            print(f"{nombre} ...")
            if nombre in _PROGRESO_PASOS:
                PROGRESO.empezar(*_PROGRESO_PASOS[nombre])
            funcion(ctx)
        paso_actual = "8 etiqueta"
        PROGRESO.empezar("etiqueta", "Etiquetando")
        git("tag", "-a", ctx.etiqueta, ctx.commit, "-m", mensaje_etiqueta(ctx, commits))
    except BaseException as e:   # 9: deshacer, N no se consume (también con Ctrl+C)
        print(f"\nFALLÓ el paso {paso_actual}: {e}", file=sys.stderr)
        git("reset", "-q", "--keep", base_commit)
        if build_info_previo is None:
            build_info.unlink(missing_ok=True)
        else:
            build_info.write_bytes(build_info_previo)
        if ctx.carpeta is not None and ctx.carpeta.exists():
            apartada = ctx.carpeta.with_name(
                f"{ctx.carpeta.name}.fallida-{datetime.now().strftime('%H%M%S')}")
            ctx.carpeta.rename(apartada)
            print(f"La carpeta incompleta quedó en {apartada}", file=sys.stderr)
        print(f"Deshecho: HEAD vuelve a {base_commit[:7]}, sin etiqueta {ctx.etiqueta}; "
              f"la versión {semver} sigue libre.", file=sys.stderr)
        if isinstance(e, KeyboardInterrupt):
            raise
        return 1
    print(f"8. etiqueta anotada {ctx.etiqueta} sobre {ctx.commit[:7]}")
    print(f"\nEntrega lista en {ctx.carpeta}")
    print(f"Para publicarla (no se ejecuta):\n   git push origin {RAMA} {ctx.etiqueta}")
    return 0


def _python_compilacion_defecto() -> str | None:
    if os.environ.get("AUTOCLAVE_PYTHON_COMPILACION"):
        return os.environ["AUTOCLAVE_PYTHON_COMPILACION"]
    venv = RAIZ.parent / "_venv_t8_producto" / "Scripts" / "python.exe"
    return str(venv) if venv.exists() else None


def _iscc_defecto() -> str:
    return os.environ.get("AUTOCLAVE_ISCC") or str(
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Entrega de una versión alpha, beta, rc o final (etapa VER)")
    ap.add_argument("--etapa", choices=ETAPAS_ENTREGA, default="alpha",
                    help="etapa de la entrega (defecto alpha); final = la versión sin sufijo")
    ap.add_argument("--base", default=BASE_DEFECTO,
                    help="versión base X.Y.Z (defecto 1.0.0; p. ej. 1.1.0 para 1.1.0-alpha.1)")
    ap.add_argument("--con-generador", action="store_true",
                    help="compila también GeneradorCodigos.spec y lo deja en la carpeta (fuera de usb/)")
    ap.add_argument("--python-compilacion", default=_python_compilacion_defecto(),
                    help="python con PyInstaller (defecto: AUTOCLAVE_PYTHON_COMPILACION o "
                         "..\\_venv_t8_producto)")
    ap.add_argument("--iscc", default=_iscc_defecto(), help="ISCC.exe de Inno Setup 6")
    ap.add_argument("--sin-suite-serie", action="store_true",
                    help="no repetir en serie las rojas de la suite en paralelo")
    # 28-oct: entrega rápida sin la suite (decisión de Cristian Cubides); el resto de
    # verificaciones previas (rama dev, árbol limpio, herramientas) sigue igual
    ap.add_argument("--sin-suite", action="store_true",
                    help="NO corre la suite de pruebas (entrega rápida, bajo responsabilidad de quien compila)")
    # ASI (9-dic): el paquete pide el Setup si cambió algo que solo el Setup
    # instala (scripts de la estación, tareas, Inno); y versión mínima
    ap.add_argument("--paquete-requiere-setup", action="store_true",
                    help="el paquete de actualización silenciosa exige instalar con el Setup")
    ap.add_argument("--paquete-version-minima", default=None,
                    help="versión mínima instalada para aplicar el paquete (p. ej. 1.0.0-beta.18)")
    args = ap.parse_args(argv)

    git = lambda *a: ic.git(RAIZ, *a)  # noqa: E731
    try:   # antes de la suite (tarda): una versión inválida no debe esperar a ella
        semver, num = planificar(git("tag", "--list").split(), args.etapa, args.base)
    except ValueError as e:
        print(f"BLOQUEA: {e}", file=sys.stderr)
        print("Entrega no iniciada: no se tocó nada.", file=sys.stderr)
        return 2
    print(f"Entrega {semver} (AppVerNum {num})")
    # ACT: antes de compilar (tarda), la clave de firma debe existir y
    # corresponder a la pública del programa
    try:
        firma_act.comprobar_par(firma_act.leer_privada(),
                                firma_act.firma_actualizacion.clave_publica())
    except (firma_act.ErrorFirma, ImportError) as e:
        print(f"BLOQUEA: ACT: firma de la entrega: {e}", file=sys.stderr)
        print("Entrega no iniciada: no se tocó nada.", file=sys.stderr)
        return 2
    print("Verificaciones previas ...")
    PROGRESO.iniciar(RAIZ, semver, claves_progreso(not args.sin_suite, args.con_generador))
    if args.sin_suite:
        print("AVISO: --sin-suite: la suite de pruebas NO se corre en esta entrega")
    try:
        previas = verificaciones_previas(
            git, (lambda: (True, "omitida (--sin-suite)")) if args.sin_suite
            else (lambda: correr_suite_real(sys.executable, RAIZ, not args.sin_suite_serie)),
            herramientas=[("el python de compilación", args.python_compilacion),
                          ("ISCC.exe", args.iscc)])
    except BaseException:
        PROGRESO.terminar(False)
        raise
    for a in previas.avisos:
        print(f"AVISO: {a}")
    if previas.errores:
        for e in previas.errores:
            print(f"BLOQUEA: {e}", file=sys.stderr)
        print("Entrega no iniciada: no se tocó nada.", file=sys.stderr)
        PROGRESO.terminar(False)
        return 2
    codigo = 1
    try:
        codigo = entregar(RAIZ, args.python_compilacion, args.iscc, args.con_generador,
                          etapa=args.etapa, base=args.base,
                          paquete_requiere_setup=args.paquete_requiere_setup,
                          paquete_version_minima=args.paquete_version_minima)
    finally:
        PROGRESO.terminar(codigo == 0)
    return codigo


if __name__ == "__main__":
    sys.exit(main())
