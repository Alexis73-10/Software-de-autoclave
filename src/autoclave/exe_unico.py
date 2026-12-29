# autoclave/exe_unico.py
#
# Punto de entrada del ejecutable único (Autoclave.exe, ver Autoclave.spec):
# un solo .exe que levanta el backend y las dos pantallas QML del PC de dos
# monitores. Se relanza a sí mismo con un rol interno para cada proceso:
#
#   Autoclave.exe                       lanzador: backend + pantallas puerta 1 y 2
#   Autoclave.exe --una-pantalla        lanzador: backend + solo la puerta 1
#   Autoclave.exe --rol backend         solo el backend (127.0.0.1:8000)
#   Autoclave.exe --rol ui --door N --screen I    una pantalla QML
#   Autoclave.exe --rol ajustes         menú de configuración PySide (el engrane)
#   Autoclave.exe --rol instalar        copia a Archivos de programa (elevado, ver instalador_exe.py)
#   Autoclave.exe --rol asociar-tactiles   (EST-06) asocia cada pantalla táctil con su
#                                       monitor sin MultiDigitizer.exe (administrador;
#                                       ver estacion/asociar_tactiles.py)
#   Autoclave.exe --rol reparar-impresora   (27-nov) crea o reasocia la cola de la
#                                       impresora térmica (administrador; tarea del paso 09)
#   Autoclave.exe --rol captura-detalle --entrada E --salida S   (RAC-01) imagen de la
#                                       vista del ciclo para el PDF del correo (offscreen)
#   Autoclave.exe --rol configurar-modulo --resultado R [--clave-archivo C]
#                                       (T20-04, tanda 20) prueba la conexión con los
#                                       módulos M31-U y, con C, cambia la contraseña
#                                       web; lo invoca el Setup (ver
#                                       estacion/configurar_modulo.py)
#   Autoclave.exe --portable            corre desde donde esté, sin ofrecer instalar
#   Autoclave.exe --esperar-pid P ...   (R11) antes de arrancar espera a que esos
#                                       procesos terminen y el puerto del backend
#                                       quede libre (relanzamiento tras reiniciar_software)
#
# ACT (2-dic): cuando el backend termina con CODIGO_ACTUALIZAR (Opciones ›
# Opciones avanzadas › Actualizar software, POST /system/update), el lanzador
# cierra las pantallas y `lanzar_actualizacion` deja el proceso que abre el
# Setup de la USB (copiado al disco local) y vuelve a abrir Autoclave al final.
#
# Instalado con el Setup (tanda 17, INS-02) corre desde
# X:\Especifika\Autoclave\programa (RutaPrograma del registro) y sus datos van
# en X:\Especifika\Autoclave\datos (RutaDatos; utils/resources.raiz_datos_exe,
# app_root). Abierto desde otra carpeta (p. ej. una USB): si el equipo tiene esa
# instalación, solo avisa que se actualiza con el Setup y termina; si no,
# ofrece instalarse en %ProgramFiles%\Especifika\Autoclave (disposición
# anterior, datos en %ProgramData%\Especifika\Autoclave) y abre la copia
# instalada (instalador_exe.py). No escribe nada en la USB.
#
# Los hijos reutilizan la carpeta de extracción del lanzador (no se borra
# mientras el lanzador siga abierto).
#
# Al cerrarse todas las pantallas (sin relanzamientos pendientes, D-04) se
# apagan las salidas con /outputs/reset y se detiene el backend; con un ciclo
# en curso (409) el backend NO se detiene hasta que el ciclo termine, para no
# matarlo con las salidas encendidas (mismo criterio que on_close de main.py).
# Los logs quedan en data/ de la carpeta de datos.
#
# R11 (tanda 11, D11-1): cuando el backend termina con
# CODIGO_REINICIO_SOFTWARE (reiniciar_software, p. ej. al cambiar la
# impresora; ya hizo el cierre ordenado de "Apagar equipo" sin apagar
# Windows), el lanzador cierra las pantallas y, ya terminado el backend, vuelve
# a abrir el mismo comando con --esperar-pid (el suyo y el del backend): una
# sola instancia. Si el relanzamiento falla queda en lanzador.log; la pantalla
# ya avisó al operador que apague y encienda el equipo si no vuelve a abrir.
#
# EST-08 (tanda 18): se retiró la cubierta de arranque de EST-07 (ventana
# Win32 negra con «Iniciando… / Starting…»). ARV-01 (29-dic): lo primero que
# hace el lanzador es abrir la ventana inicial con el fondo, el logo y el riel
# de la intro, sin textos (estacion/ventana_inicial.py); antes de ella se ve el
# escritorio de la estación (paso 07, EST-09).
#
# REI-01 (tanda 18): al terminar el asistente de instalación con éxito, el
# lanzador reinicia el PC (shutdown /r /t 0), solo en el ejecutable compilado
# en Windows (AUTOCLAVE_REINICIO_PC=1 lo activa a propósito, =0 nunca). Si
# Windows no reinicia, se sigue con el arranque normal como antes.

import argparse
import logging
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

# Misma URL que autoclave.ui_qml.app.BACKEND_URL; aquí como constante para no
# cargar PySide6 y todos los puentes en el lanzador solo por ella (la igualdad
# la vigila tests/test_t_arranque_interfaz_lista.py).
BACKEND_URL = "http://127.0.0.1:8000"


def _sin_consola() -> None:
    """Sin consola (console=False) stdout/stderr son None y uvicorn/print fallan."""
    if sys.stdout is None or sys.stderr is None:
        nulo = open(os.devnull, "w", encoding="utf-8")
        sys.stdout = sys.stdout or nulo
        sys.stderr = sys.stderr or nulo


def _log_a_archivo(nombre: str) -> None:
    from autoclave.utils.paths import app_root
    ruta = app_root() / "data" / nombre
    ruta.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(ruta, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.INFO)
    # VER-05: la primera línea de cada log dice qué compilación corre
    from autoclave._version import version_completa
    logging.getLogger("autoclave.exe_unico").info("Autoclave %s (%s)", version_completa(), nombre)


def escribir_version(ruta: str) -> int:
    """VER-04 (§2.2 paso 5 de la etapa VER): escribe la versión en `ruta` (JSON) y
    sale, sin abrir el enlace de E/S, el backend ni ninguna ventana. Lo usa
    tools/entrega/compilar_entrega.py para comprobar el .exe compilado."""
    import json
    from autoclave import _version
    datos = {"version_semver": _version.VERSION_SEMVER, "version_pep440": _version.__version__,
             "mostrada": _version.version_mostrada(), "completa": _version.version_completa(),
             "compilacion": _version._info_compilacion(), "congelado": bool(getattr(sys, "frozen", False))}
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)
    return 0


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Autoclave — ejecutable único")
    parser.add_argument("--rol", choices=("lanzador", "backend", "ui", "ajustes", "instalar",
                                          "asociar-tactiles", "configurar-modulo",
                                          "reparar-impresora", "captura-detalle",
                                          "verificar-actualizacion"),
                        default="lanzador")
    parser.add_argument("--door", type=int, choices=(1, 2), default=1)
    parser.add_argument("--screen", type=int, default=0)
    parser.add_argument("--una-pantalla", action="store_true")
    parser.add_argument("--portable", action="store_true")
    parser.add_argument("--monitor-puerta1", type=int, default=0)
    parser.add_argument("--monitor-puerta2", type=int, default=1)
    parser.add_argument("--esperar-pid", type=int, action="append", default=None)
    parser.add_argument("--escribir-version", metavar="RUTA", default=None)   # VER-04
    args, sobrantes = parser.parse_known_args(argv)
    # EST-06: las opciones propias de --rol asociar-tactiles (--respaldo, --log,
    # --tope-s) pasan a su módulo; T20-04: igual las de --rol configurar-modulo
    # (--resultado, --clave-archivo, --ip, --puerto, --idioma); con cualquier
    # otro rol, error como antes
    if sobrantes and args.rol not in ("asociar-tactiles", "configurar-modulo",
                                      "captura-detalle", "verificar-actualizacion"):
        parser.error("argumentos no reconocidos: " + " ".join(sobrantes))
    args.sobrantes = sobrantes
    args.esperar_pid = list(args.esperar_pid or [])
    return args


def _cmd_propio(*args: str) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, *args]
    return [sys.executable, "-m", "autoclave.exe_unico", *args]


def _backend_responde(url: str) -> bool:
    import requests
    try:
        # cualquier respuesta sirve: hasta tener el control responde 503 salvo /arranque
        requests.get(f"{url}/status", timeout=0.8)
        return True
    except requests.RequestException:
        return False


def _apagar_backend(url: str, proc, logger) -> None:
    import requests
    while proc.poll() is None:
        try:
            r = requests.post(f"{url}/outputs/reset", timeout=5)
            if r.status_code == 409:
                logger.warning("Ciclo en curso: el backend sigue hasta que termine")
                time.sleep(5)
                continue
            logger.info("outputs/reset: %s", r.status_code)
        except requests.RequestException as e:
            logger.warning("outputs/reset falló: %s", e)
        break
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    logger.info("Backend detenido")


# ── R11: relanzamiento con una sola instancia ──────────────────────────────

TOPE_ESPERA_INSTANCIA_S = 60.0


def _pid_vivo(pid: int) -> bool:
    try:
        import psutil
        if not psutil.pid_exists(pid):
            return False
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except Exception:
        return False   # sin psutil o proceso ya ido: decide el puerto


def _puerto_backend_ocupado() -> bool:
    """True si algo escucha en el puerto del backend (127.0.0.1:8000)."""
    from autoclave.ui_qml.app import BACKEND_URL
    url = urlparse(BACKEND_URL)
    try:
        with socket.create_connection((url.hostname or "127.0.0.1", url.port or 8000),
                                      timeout=0.5):
            return True
    except OSError:
        return False


def esperar_instancia_anterior(pids, tope_s: float = TOPE_ESPERA_INSTANCIA_S, pid_vivo=None,
                               puerto_ocupado=None, reloj=time.monotonic, dormir=None,
                               pausa_s: float = 0.25, log=None) -> bool:
    """Espera a que terminen los procesos `pids` (lanzador y backend
    anteriores) y a que el puerto del backend quede libre. False si vence el
    tope: queda en el log y se sigue; el lanzador usa entonces el backend que
    responda y no arranca otro (nunca dos backends escuchando)."""
    pid_vivo = pid_vivo or _pid_vivo
    puerto_ocupado = puerto_ocupado or _puerto_backend_ocupado
    dormir = dormir or time.sleep
    log = log or logging.getLogger("autoclave.exe_unico")
    pendientes = [p for p in pids if p]
    limite = reloj() + tope_s
    while True:
        pendientes = [p for p in pendientes if pid_vivo(p)]
        if not pendientes and not puerto_ocupado():
            log.info("Instancia anterior terminada y puerto del backend libre")
            return True
        if reloj() >= limite:
            log.error("La instancia anterior no terminó en %.0f s (procesos vivos: %s); se sigue: "
                      "si hay un backend escuchando se usa ese y no se arranca otro",
                      tope_s, pendientes or "ninguno")
            return False
        dormir(pausa_s)


def _sin_esperar_pid(argv) -> list[str]:
    salida, saltar = [], False
    for a in argv:
        if saltar:
            saltar = False
        elif a == "--esperar-pid":
            saltar = True
        elif not a.startswith("--esperar-pid="):
            salida.append(a)
    return salida


def relanzar_software(argv, pids, popen=None, log=None) -> bool:
    """Vuelve a abrir el mismo comando con que arrancó este lanzador (el .exe
    congelado, o `python -m autoclave.exe_unico` en desarrollo), desligado de
    este proceso y con --esperar-pid para que la instancia nueva espere a que
    esta y su backend hayan terminado. False si no se pudo (queda en el log)."""
    popen = popen or subprocess.Popen
    log = log or logging.getLogger("autoclave.exe_unico")
    extra = []
    for pid in pids:
        if pid:
            extra += ["--esperar-pid", str(pid)]
    cmd = _cmd_propio(*_sin_esperar_pid(argv), *extra)
    entorno = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    entorno.pop("_MEIPASS2", None)
    entorno.pop("AUTOCLAVE_EXE_UNICO", None)
    banderas = 0
    if sys.platform == "win32":
        banderas = (getattr(subprocess, "DETACHED_PROCESS", 0)
                    | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    try:
        popen(cmd, cwd=os.getcwd(), env=entorno, creationflags=banderas, close_fds=True)
    except Exception:
        log.exception("Reinicio del software: no se pudo volver a abrir Autoclave (%s). "
                      "Si no vuelve a abrir, apague y encienda el equipo", " ".join(cmd))
        return False
    log.warning("Reinicio del software: Autoclave relanzado: %s", " ".join(cmd))
    return True


def _cerrar_reposo_instalacion(proc, logger) -> None:
    """W10: cierra la pantalla 2 de Reposo de instalación (no tiene backend ni
    salidas: solo muestra logo, reloj y aviso)."""
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
    logger.info("Pantalla 2 de Reposo de instalación cerrada")


# ── REI-01: reinicio del PC al terminar el asistente ──────────────────────

VARIABLE_REINICIO_PC = "AUTOCLAVE_REINICIO_PC"
TOPE_REINICIO_PC_S = 30.0


def reinicio_pc_activo(entorno=os.environ, congelado=None, plataforma=None) -> bool:
    """Solo en Windows. Por defecto solo en el ejecutable compilado;
    AUTOCLAVE_REINICIO_PC=1 lo activa a propósito y =0 lo desactiva siempre."""
    if (plataforma or sys.platform) != "win32":
        return False
    valor = (entorno.get(VARIABLE_REINICIO_PC) or "").strip()
    if valor == "0":
        return False
    if valor == "1":
        return True
    return bool(getattr(sys, "frozen", False) if congelado is None else congelado)


def _comando_reinicio_pc(entorno=os.environ) -> list[str]:
    # ruta completa: no depende del PATH de la sesión
    raiz = entorno.get("SystemRoot") or r"C:\Windows"
    return [os.path.join(raiz, "System32", "shutdown.exe"), "/r", "/t", "0"]


def reiniciar_pc(log, activo=None, ejecutar=None) -> bool:
    """Pide a Windows reiniciar el PC ya. True si Windows lo aceptó (código 0);
    False si está desactivado, si Windows lo niega o falla, o si se agota el
    tiempo: queda en el log y el llamador sigue con el arranque normal."""
    activo = reinicio_pc_activo() if activo is None else activo
    if not activo:
        log.info("Reinicio del PC desactivado (desarrollo o %s=0): se sigue con el arranque normal",
                 VARIABLE_REINICIO_PC)
        return False
    ejecutar = ejecutar or subprocess.run
    cmd = _comando_reinicio_pc()
    try:
        r = ejecutar(cmd, capture_output=True, text=True, timeout=TOPE_REINICIO_PC_S,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        log.exception("Reinicio del PC: no se pudo ejecutar %s; se sigue con el arranque normal",
                      " ".join(cmd))
        return False
    if r.returncode != 0:
        detalle = (getattr(r, "stderr", "") or getattr(r, "stdout", "") or "").strip()
        log.error("Reinicio del PC denegado por Windows (código %s: %s); se sigue con el arranque normal",
                  r.returncode, detalle)
        return False
    log.warning("Instalación completada: reinicio del PC pedido a Windows (%s)", " ".join(cmd))
    return True


TOPE_ESPERA_REINICIO_PC_S = 120.0   # DECISIÓN SIN CONFIRMAR (V18-01)


def esperar_reinicio_pc(tope_s: float = TOPE_ESPERA_REINICIO_PC_S, reloj=time.monotonic,
                        dormir=time.sleep, pausa_s: float = 1.0) -> None:
    """Espera a que Windows cierre este proceso al reiniciar. Si vuelve, el
    reinicio no ocurrió (lo bloqueó una aplicación o se canceló)."""
    limite = reloj() + tope_s
    while reloj() < limite:
        dormir(pausa_s)


# ── ACT (2-dic): actualización desde la USB ────────────────────────────────

TOPE_VIVO_ESPERA_S = 15.0


def _version_instalada() -> str:
    from autoclave import _version
    return _version.VERSION_SEMVER


def lanzar_actualizacion(argv, pids, datos=None, popen=None, log=None, sha256=None,
                         carpeta=None, tope_vivo_s: float = TOPE_VIVO_ESPERA_S,
                         dormir=time.sleep, reloj=time.monotonic, clave=None) -> bool:
    """El backend terminó con CODIGO_ACTUALIZAR tras el cierre ordenado: toma
    el pedido (core/runtime/actualizacion.py), vuelve a comprobar la suma de la
    copia del Setup y deja un proceso de PowerShell, desligado y FUERA de la
    carpeta del programa, que espera a que este lanzador y el backend
    terminen, abre el Setup con su asistente (Windows pide la confirmación de
    administrador) y, al cerrarse, vuelve a abrir Autoclave con el mismo
    comando. Si algo falla antes de lanzarlo, o el proceso no da señal de vida
    en `tope_vivo_s` (SAF-03: antivirus, política de PowerShell), relanza
    Autoclave como R11. True si quedó lanzado el proceso de espera."""
    from autoclave.core.runtime import actualizacion as act
    popen = popen or subprocess.Popen
    log = log or logging.getLogger("autoclave.exe_unico")
    sha256 = sha256 or act.sha256_archivo
    carpeta = Path(carpeta) if carpeta is not None else act.carpeta_copia()
    if datos is None:
        from autoclave.utils.paths import app_root
        datos = app_root() / "data"
    pedido = act.tomar_pedido(datos)
    relanzar = _cmd_propio(*_sin_esperar_pid(argv))
    motivo = ""
    if pedido is None:
        motivo = "sin pedido válido"
    elif Path(pedido["setup"]).parent.resolve() != carpeta.resolve():
        # SAF-02: el pedido está en datos\ (escribible): solo la carpeta propia
        motivo = "el Setup del pedido no está en la carpeta de la copia"
    elif act.relacion(pedido["version_nueva"], _version_instalada()) == "anterior":
        # SAF-B1: datos\ es escribible; nunca volver a una versión anterior
        motivo = "versión anterior a la instalada"
    elif not all(act.ruta_apta(r) for r in (pedido["setup"], relanzar[0], os.getcwd())):
        motivo = "ruta con corchetes"
    else:
        # SAF-02: la suma sale del SHA256SUMS.txt FIRMADO junto a la copia, no
        # del pedido (datos\ es escribible por Usuarios)
        suma, motivo_firma = act.suma_firmada_de_copia(carpeta, Path(pedido["setup"]).name, clave)
        if suma is None:
            motivo = f"sin firma válida de Especifika ({motivo_firma})"
        elif suma != pedido["sha256"]:
            motivo = "el pedido no coincide con la suma firmada"
    if not motivo:
        try:
            if sha256(pedido["setup"]) != pedido["sha256"]:
                motivo = "la copia del Setup no coincide con su suma"
        except OSError as e:
            motivo = f"copia del Setup ilegible ({type(e).__name__}: {e})"

    def sin_actualizar(texto):
        log.error("Actualización: %s; se vuelve a abrir Autoclave sin actualizar", texto)
        if pedido is not None:
            act.marcar_lanzado(datos, pedido, False, texto)
        relanzar_software(argv, pids, popen=popen, log=log)
        return False

    if motivo:
        return sin_actualizar(motivo)
    vivo = carpeta / act.NOMBRE_VIVO
    try:
        vivo.unlink()
    except OSError:
        pass
    entorno = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    entorno.pop("_MEIPASS2", None)
    entorno.pop("AUTOCLAVE_EXE_UNICO", None)
    entorno.update(act.entorno_espera(pedido["setup"], pedido["sha256"], relanzar, os.getcwd(),
                                      pids, carpeta / act.NOMBRE_LOG_ESPERA, vivo,
                                      marca=act.marca_setup(datos)))
    banderas = 0
    if sys.platform == "win32":
        # ACT-FIX (9-dic): NO usar DETACHED_PROCESS. Con esa bandera powershell.exe
        # sale con código 0 sin ejecutar -EncodedCommand (verificado en Windows con
        # python y pythonw), y el lanzador relanzaba Autoclave sin abrir el Setup.
        # CREATE_NO_WINDOW da consola oculta propia; CREATE_NEW_PROCESS_GROUP lo
        # separa del grupo del lanzador; stdio en DEVNULL evita heredar handles.
        banderas = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                    | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    try:
        # cwd fuera de la carpeta del programa: el Setup la reemplaza
        proc = popen(act.comando_espera(entorno), cwd=str(carpeta), env=entorno,
                     creationflags=banderas, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)
    except Exception as e:
        log.exception("Actualización: no se pudo lanzar el proceso que abre el Setup")
        return sin_actualizar(f"{type(e).__name__}: {e}")
    # SAF-03: señal de vida del script (lo primero que hace)
    limite = reloj() + tope_vivo_s
    while not vivo.exists():
        if reloj() >= limite or (proc is not None and proc.poll() is not None):
            codigo = None
            try:
                if proc is not None:
                    codigo = proc.poll()
                    if codigo is None:
                        proc.kill()
            except Exception:
                pass
            detalle = ("sin señal de vida en %.0f s" % tope_vivo_s if codigo is None
                       else "PowerShell salió con código %s" % codigo)
            return sin_actualizar("el proceso que abre el Setup no arrancó (%s)" % detalle)
        dormir(0.25)
    act.marcar_lanzado(datos, pedido, True)
    log.warning("Actualización a %s: se abre el Setup %s; al cerrarse se vuelve a abrir "
                "Autoclave (registro en %s)", pedido["version_nueva"], pedido["setup"],
                carpeta / act.NOMBRE_LOG_ESPERA)
    return True


# ── ASI (8-dic): actualización silenciosa con paquete firmado ──────────────

def _datos_por_defecto() -> Path:
    from autoclave.utils.paths import app_root
    return app_root() / "data"


def aplicacion_pendiente_frena(log, datos=None, ahora=None) -> bool:
    """True si hay un pedido de aplicación reciente: este lanzador no abre
    Autoclave (bloquearía la carpeta programa mientras la tarea de sistema la
    cambia); la tarea lo vuelve a abrir al terminar. Un pedido vencido se
    aparta y se abre normal: nunca quedar sin software. Ante un error, False."""
    try:
        from autoclave.core.runtime import paquete_actualizacion as pa
        datos = Path(datos) if datos is not None else _datos_por_defecto()
        pedido = pa.aplicacion_pendiente(datos, ahora=ahora)
        if pedido is not None:
            log.warning("Actualización a %s pendiente de aplicar: la tarea de sistema la aplica "
                        "y vuelve a abrir Autoclave; este lanzador no abre nada",
                        pedido.get("version_nueva"))
            return True
        if pa.vencer_pedido(datos):
            log.error("Había un pedido de actualización vencido (la tarea de sistema no lo "
                      "aplicó): se aparta y se abre Autoclave normal")
    except Exception:
        log.exception("No se pudo revisar si hay una actualización pendiente; se abre normal")
    return False


def _anular_aplicacion(log, datos=None) -> None:
    try:
        from autoclave.core.runtime import paquete_actualizacion as pa
        datos = Path(datos) if datos is not None else _datos_por_defecto()
        pa.vencer_pedido(datos)
        pa.borrar_preparacion(datos)
    except Exception:
        log.exception("Actualización: no se pudo anular el pedido de aplicación")


def reiniciar_para_actualizar(argv, pids, log, datos=None, reiniciar=None, esperar=None,
                              relanzar=None) -> bool:
    """El backend cerró en orden con CODIGO_ACTUALIZAR_REINICIAR: se reinicia
    Windows. Si Windows no reinicia (desactivado, denegado o no ocurre en el
    tope), se anula el pedido y se vuelve a abrir Autoclave sin actualizar.
    True si Windows aceptó el reinicio y este proceso sigue (no debería)."""
    reiniciar = reiniciar or reiniciar_pc
    esperar = esperar or esperar_reinicio_pc
    relanzar = relanzar or relanzar_software
    if reiniciar(log):
        esperar()
        log.error("Actualización: Windows aceptó el reinicio pero no se reinició en %.0f s; "
                  "se anula y se vuelve a abrir Autoclave", TOPE_ESPERA_REINICIO_PC_S)
    else:
        log.error("Actualización: Windows no reinició; se anula y se vuelve a abrir Autoclave")
    _anular_aplicacion(log, datos)
    relanzar(argv, pids, log=log)
    return False


# ── ARV (29-dic): arranque rápido ──────────────────────────────────────────

def _segundos_desde_inicio() -> float | None:
    """Segundos desde que Windows creó este proceso: lo que tardó en cargar el
    ejecutable (disco, antivirus) antes de correr código de Autoclave."""
    try:
        import psutil
        return max(0.0, time.time() - psutil.Process().create_time())
    except Exception:
        return None


def asegurar_prioridad_normal(log, proceso=None, plataforma=None) -> None:
    """ARV-03: el Programador de tareas abre Autoclave por debajo de lo normal
    si la tarea no fija prioridad, y los hijos la heredan. Se sube a normal
    (nunca se baja) antes de abrir pantallas y backend; cubre también los
    equipos cuya tarea es de una versión anterior."""
    if (plataforma or sys.platform) != "win32":
        return
    try:
        import psutil
        p = proceso or psutil.Process()
        if p.nice() in (psutil.BELOW_NORMAL_PRIORITY_CLASS, psutil.IDLE_PRIORITY_CLASS):
            p.nice(psutil.NORMAL_PRIORITY_CLASS)
            log.info("Prioridad del proceso: de por debajo de lo normal a normal")
    except Exception:
        log.exception("No se pudo fijar la prioridad normal; se sigue")


def _tomar_instancia(args):
    """V17-s2-01: mutex con nombre de la sesión (estacion/instancia_unica.py).
    Devuelve la Instancia o None si la protección no está activa (desarrollo).
    Relanzado por R11 (--esperar-pid), espera a que la instancia anterior
    suelte el mutex, con el mismo tope que esperar_instancia_anterior."""
    try:
        from autoclave.estacion import instancia_unica
        if not instancia_unica.activa():
            return None
        tope = TOPE_ESPERA_INSTANCIA_S if args.esperar_pid else 0.0
        return instancia_unica.tomar(esperar_s=tope)
    except Exception as e:   # pragma: no cover - tomar() ya no lanza
        from types import SimpleNamespace
        return SimpleNamespace(primera=True, error=f"{type(e).__name__}: {e}", soltar=lambda: None)


def _lanzador(args) -> int:
    # V17-s2-01: un solo lanzador por sesión
    instancia = _tomar_instancia(args)
    if instancia is not None and not instancia.primera:
        # DECISIÓN SIN CONFIRMAR: no había otra protección contra un segundo
        # lanzador (solo se reutilizaba el backend); lo más seguro es no
        # lanzar nada: ni backend ni pantallas
        try:
            _log_a_archivo("lanzador.log")
        except Exception:
            pass
        logging.getLogger("autoclave.exe_unico").error(
            "Ya hay un lanzador de Autoclave en esta sesión: este no abre el backend ni las pantallas")
        return 0
    try:
        return _lanzador_principal(args, instancia)
    finally:
        if instancia is not None:
            instancia.soltar()   # el mutex vive mientras viva el lanzador


def _pantallas(args) -> list:
    """[(puerta, monitor)] que abre este lanzador."""
    p = [(1, args.monitor_puerta1)]
    return p if args.una_pantalla else p + [(2, args.monitor_puerta2)]


def _lanzador_principal(args, instancia=None) -> int:
    _log_a_archivo("lanzador.log")
    logger = logging.getLogger("autoclave.exe_unico")
    s = _segundos_desde_inicio()
    logger.info("Lanzador iniciado%s", "" if s is None else
                f" ({s:.2f} s desde que Windows abrió el proceso)")
    asegurar_prioridad_normal(logger)
    ventana_inicial = {"v": None}
    try:
        return _lanzador_con_ventana(args, instancia, logger, ventana_inicial)
    finally:
        if ventana_inicial["v"] is not None:
            ventana_inicial["v"].cerrar()


def _lanzador_con_ventana(args, instancia, logger, ventana_inicial) -> int:
    from autoclave.estacion import ventana_inicial as vi
    from autoclave.utils.paths import app_root
    entorno = {**os.environ, "AUTOCLAVE_EXE_UNICO": "1", "PYTHONIOENCODING": "utf-8"}
    entorno.pop("AUTOCLAVE_BACKEND_URL", None)   # siempre contra el backend real
    entorno.pop(vi.VARIABLE_PID, None)

    def abrir_ventana_inicial():
        if ventana_inicial["v"] is None:
            ventana_inicial["v"] = vi.abrir_en_lanzador(_pantallas(args), app_root() / "data", entorno)

    if instancia is not None and getattr(instancia, "error", None):
        logger.error("No se pudo comprobar si hay otro lanzador (%s): se sigue sin esa protección",
                     instancia.error)
    if args.esperar_pid:
        # R11: relanzado tras reiniciar_software; una sola instancia
        abrir_ventana_inicial()
        esperar_instancia_anterior(args.esperar_pid, log=logger)
    if aplicacion_pendiente_frena(logger):
        return 0
    abrir_ventana_inicial()   # antes de los imports de Qt de abajo

    from autoclave.installation import backend_guard
    from autoclave.ui_qml import barra_tareas
    from autoclave.ui_qml.doble_pantalla import vigilar_pantallas

    from autoclave.ui_qml.bridge.puente_instalacion import motivo_instalacion, requiere_instalacion
    from autoclave.ui_qml.doble_pantalla import CODIGO_INSTALACION_TERMINADA

    cwd = str(app_root())

    # Sin perfil de instalación (PC nuevo) o con uno inválido: primero solo el
    # asistente, sin backend (no lo necesita). ARR-06 (tanda 18): cada pantalla
    # muestra antes la intro de arranque con el motivo (ui_qml/app.py).
    # W10 (D10-4): con dos pantallas, la puerta 2 muestra entretanto el Reposo
    # con el aviso de instalación en curso. REI-01 (tanda 18): al terminar el
    # asistente (código 3) se reinicia el PC; si Windows no reinicia (o en
    # desarrollo), se cierra el Reposo y se sigue con el arranque normal ya
    # con el perfil nuevo (fuera de la vigilancia de caídas, así que no cuenta
    # como relanzamiento).
    if requiere_instalacion():
        if motivo_instalacion() == "invalido":
            logger.warning("Perfil de instalación inválido: se abre el asistente")
        else:
            logger.warning("Sin perfil de instalación: se abre el asistente")
        asistente = subprocess.Popen(
            _cmd_propio("--rol", "ui", "--door", "1", "--screen", str(args.monitor_puerta1)),
            cwd=cwd, env=entorno)
        reposo = None
        if not args.una_pantalla:
            try:
                reposo = subprocess.Popen(
                    _cmd_propio("--rol", "ui", "--door", "2", "--screen", str(args.monitor_puerta2)),
                    cwd=cwd, env=entorno)
            except Exception:
                logger.exception("No se pudo abrir la pantalla 2 en Reposo de instalación")
        try:
            codigo = asistente.wait()
        finally:
            _cerrar_reposo_instalacion(reposo, logger)
        if codigo != CODIGO_INSTALACION_TERMINADA or requiere_instalacion():
            logger.error("Asistente cerrado sin completar la instalación (código %s)", codigo)
            return 1
        # REI-01: la fila equipo_instalado ya quedó escrita y la base cerrada
        # dentro del proceso del asistente (puente_instalacion.instalar), que
        # ya terminó. V18-02: sin perfil este lanzador no arrancó backend; si
        # aun así hay uno escuchando (huérfano), no se reinicia el PC
        if _backend_responde(BACKEND_URL) or _puerto_backend_ocupado():
            logger.error("Instalación completada, pero hay un backend escuchando en %s: no se "
                         "reinicia el PC; se sigue con el arranque normal", BACKEND_URL)
        elif reiniciar_pc(logger):
            # V18-01: código 0 solo dice que Windows aceptó la orden; si una
            # aplicación o alguien lo cancela, el equipo no queda sin Autoclave
            esperar_reinicio_pc()
            logger.error("Windows aceptó el reinicio pero el PC no se reinició en %.0f s: "
                         "se sigue con el arranque normal", TOPE_ESPERA_REINICIO_PC_S)
        logger.info("Instalación completada: arranque normal")

    import threading
    from autoclave.backend import reinicio

    backend = {"proc": None}
    # R8: solo el backend que este lanzador vigila sabe reiniciarse (SAF-06)
    entorno_backend = {**entorno, reinicio.VARIABLE_RELANZABLE: "1"}
    fin_vigilancia = threading.Event()
    lock_lanzar = threading.Lock()
    # R11: el backend terminó con CODIGO_REINICIO_SOFTWARE
    reinicio_software = threading.Event()

    def lanzar_backend():
        # TMG-04 (revisión R8): no relanzar si las pantallas ya se cerraron
        # (el finally apagaría el proceso viejo y quedaría uno huérfano)
        with lock_lanzar:
            if backend["proc"] is not None and fin_vigilancia.is_set():
                logger.warning("Pantallas cerradas: no se relanza el backend")
                return
            proc = subprocess.Popen(_cmd_propio("--rol", "backend"), cwd=cwd, env=entorno_backend)
            backend_guard.write_backend_pid(proc.pid)
            backend["proc"] = proc
            logger.info("Backend lanzado (PID %d)", proc.pid)   # los logs llevan marca de tiempo

    hilos = {"vigilancia": None}

    def preparar_backend():
        # Corre en paralelo con el lanzamiento de las pantallas: la limpieza de
        # un backend viejo y el Popen ya no retrasan la apertura de las ventanas
        # (su intro muestra las etapas reales de GET /arranque).
        try:
            if _backend_responde(BACKEND_URL):
                logger.warning("Ya hay un backend en %s: se usa ese y no se arranca otro", BACKEND_URL)
                return
            backend_guard.cleanup_stale_backend()
            lanzar_backend()
            # R8 (D8-5.12): el backend se reinicia para aplicar una reasignación de E/S
            hilo = threading.Thread(target=reinicio.vigilar_reinicios,
                                    args=(lambda: backend["proc"], lanzar_backend, fin_vigilancia),
                                    kwargs={"log": logger,
                                            "al_reiniciar_software": reinicio_software.set},
                                    name="vigilancia-reinicio-backend",
                                    daemon=True)
            hilo.start()
            hilos["vigilancia"] = hilo
        except Exception:
            logger.exception("No se pudo preparar el backend")

    hilo_backend = threading.Thread(target=preparar_backend, name="preparar-backend", daemon=True)
    pantallas = _pantallas(args)
    cmds = [_cmd_propio("--rol", "ui", "--door", str(p), "--screen", str(m)) for p, m in pantallas]

    def lanzar_pantalla(cmd):
        proc = subprocess.Popen(cmd, cwd=cwd, env=entorno)
        logger.info("Pantalla lanzada (PID %d): %s", proc.pid, " ".join(cmd[-4:]))
        return proc

    logger.info("Lanzando pantallas y backend en paralelo")
    hilo_backend.start()
    try:
        vigilar_pantallas(cmds, lanzar_pantalla,
                          barra=barra_tareas, detener=reinicio_software)
    finally:
        hilo_backend.join(30)   # que el backend lanzado (si lo hay) quede registrado antes de apagarlo
        with lock_lanzar:
            fin_vigilancia.set()
        hilo_vigilancia = hilos["vigilancia"]
        if hilo_vigilancia is not None:
            hilo_vigilancia.join(5)
        with lock_lanzar:
            proc = backend["proc"]
        if proc is not None:
            _apagar_backend(BACKEND_URL, proc, logger)
        # SAF-04 (revisión R11): las pantallas pueden haberse cerrado por su
        # cuenta justo cuando el backend salió con el código de software,
        # antes de que el vigilante lo viera: también es un reinicio
        codigo_backend = proc.poll() if proc is not None else None
        argv = getattr(args, "argv_original", None)
        argv = sys.argv[1:] if argv is None else argv
        if codigo_backend == reinicio.CODIGO_ACTUALIZAR_REINICIAR:
            # ASI (8-dic): paquete preparado y pedido escrito; se reinicia
            # Windows y la tarea de sistema cambia la carpeta programa
            pids = [os.getpid(), getattr(proc, "pid", None)]
            try:
                reiniciar_para_actualizar(argv, pids, log=logger)
            except Exception:
                logger.exception("Actualización: error inesperado al reiniciar; se vuelve a abrir Autoclave")
                _anular_aplicacion(logger)
                relanzar_software(argv, pids, log=logger)
        elif codigo_backend == reinicio.CODIGO_ACTUALIZAR:
            # ACT (2-dic): cierre ordenado hecho; se abre el Setup y, al
            # cerrarse, Autoclave vuelve a abrir
            pids = [os.getpid(), getattr(proc, "pid", None)]
            try:
                lanzar_actualizacion(argv, pids, log=logger)
            except Exception:
                # SAF-05: nunca quedar sin software
                logger.exception("Actualización: error inesperado; se vuelve a abrir Autoclave")
                relanzar_software(argv, pids, log=logger)
        elif reinicio_software.is_set() or codigo_backend == reinicio.CODIGO_REINICIO_SOFTWARE:
            # guardar → cerrar → relanzar: el backend ya terminó su cierre
            # ordenado; la instancia nueva espera además a este proceso
            relanzar_software(argv, [os.getpid(), getattr(proc, "pid", None)], log=logger)
    return 0


def main(argv=None) -> int:
    _sin_consola()
    args = _parse_args(argv)
    args.argv_original = list(sys.argv[1:] if argv is None else argv)   # R11
    if args.escribir_version:
        return escribir_version(args.escribir_version)
    if args.rol == "backend":
        from autoclave.backend.main import main as backend_main
        backend_main()   # escribe su propio data/backend.log en el .exe
        return 0
    if args.rol == "ui":
        _log_a_archivo(f"ui_puerta{args.door}.log")
        from autoclave.ui_qml.app import main as ui_main
        return ui_main(["--door", str(args.door), "--screen", str(args.screen)])
    if args.rol == "ajustes":
        _log_a_archivo("ajustes.log")
        sys.argv = sys.argv[:1]
        from autoclave.ui_pyside.app import main as ajustes_main
        ajustes_main()
        return 0
    if args.rol == "instalar":
        from autoclave.instalador_exe import instalar
        return instalar()
    if args.rol == "asociar-tactiles":
        # EST-06: sin Qt ni backend; requiere administrador (ver el módulo).
        # V17-s2-04: sin log de archivo se sigue (la herramienta escribe además
        # en el log de la estación)
        try:
            _log_a_archivo("asociar_tactiles.log")
        except Exception:
            pass
        from autoclave.estacion.asociar_tactiles import main as asociar_main
        return asociar_main(args.sobrantes)
    if args.rol == "reparar-impresora":
        # Ajuste 27-nov: lo corre como SYSTEM la tarea del paso 09 del Setup
        # en cada arranque (cola de la impresora térmica tras un cambio de
        # impresora); sin Qt ni backend
        try:
            _log_a_archivo("reparar_impresora.log")
        except Exception:
            pass
        from autoclave.estacion.reparar_impresora import main as reparar_main
        return reparar_main(args.sobrantes)
    if args.rol == "configurar-modulo":
        # T20-04: sin Qt ni backend; lo invoca el Setup. Sin log de archivo se
        # sigue (el resultado va además al JSON de --resultado).
        try:
            _log_a_archivo("configurar_modulo.log")
        except Exception:
            pass
        from autoclave.estacion.configurar_modulo import main as configurar_main
        return configurar_main(args.sobrantes)
    if args.rol == "captura-detalle":
        # RAC-01 (8-dic): imagen de la vista del ciclo para el PDF del correo;
        # Qt offscreen, sin backend, red ni salidas (exportacion/captura_detalle.py)
        try:
            _log_a_archivo("captura_detalle.log")
        except Exception:
            pass
        from autoclave.ui_qml.exportacion.captura_detalle import main as captura_main
        return captura_main(args.sobrantes)
    if args.rol == "verificar-actualizacion":
        # ASI (8-dic): segunda verificación del paquete; lo corre como SYSTEM
        # la tarea de actualización antes de cambiar la carpeta programa
        try:
            _log_a_archivo("verificar_actualizacion.log")
        except Exception:
            pass
        from autoclave.estacion.verificar_actualizacion import main as verificar_main
        return verificar_main(args.sobrantes)
    if getattr(sys, "frozen", False) and not args.portable:
        from autoclave.instalador_exe import esta_instalado_aqui, ofrecer_instalacion
        if not esta_instalado_aqui():
            ofrecer_instalacion()   # antes de cualquier log: nada se escribe junto a este .exe
            return 0
    return _lanzador(args)


if __name__ == "__main__":
    sys.exit(main())
