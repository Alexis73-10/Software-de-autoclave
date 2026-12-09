"""TAC-01 (9-dic): tarea que reaplica la asociación táctil → monitor en cada
inicio de sesión (Windows la cruza al arrancar con dos pantallas iguales).

- asociación guardada por la herramienta propia (`digimon.guardar_asociacion`,
  `asociar_tactiles.ejecutar`) con dobles: sin registro ni ventanas;
- funciones puras de `_fijar_tactiles_puras.ps1` con datos ficticios (se
  saltan sin PowerShell);
- texto de `fijar_tactiles.ps1`, del paso 06, su inverso, el puente y el
  Setup (estático: nunca se ejecutan, cambiarían el registro y los
  dispositivos)."""

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from autoclave.estacion import asociar_tactiles as at
from autoclave.estacion import digimon

pytestmark = pytest.mark.req("TAC-01")

RAIZ = Path(__file__).resolve().parents[1]
ESTACION = RAIZ / "tools" / "estacion"
INSTALADOR = RAIZ / "tools" / "instalador"
GUID_HID = "{4d1e55b2-f16f-11cf-88cb-001111000030}"
GUID_MON = "{e6f07b5f-ee97-4a90-b076-33f57bf4eaa7}"
HID_A = "\\\\?\\HID#VID_27C0&PID_0859&MI_00&Col01#8&2eb0752&0&0000#" + GUID_HID
HID_B = "\\\\?\\HID#VID_27C0&PID_0859&MI_00&Col01#8&38bb91dd&0&0000#" + GUID_HID
MON_1 = "\\\\?\\DISPLAY#RTK1920#5&2462d1b3&0&UID260#" + GUID_MON
MON_2 = "\\\\?\\DISPLAY#RTK1920#5&2462d1b3&0&UID261#" + GUID_MON

POWERSHELL = shutil.which("powershell.exe") or shutil.which("pwsh")
CON_POWERSHELL = pytest.mark.skipif(POWERSHELL is None, reason="sin PowerShell")


def _ps(nombre, carpeta=ESTACION):
    return (carpeta / nombre).read_text(encoding="ascii")


# ── asociación guardada (Python) ─────────────────────────────────────────────

def test_guardar_asociacion_solo_pares_validos_y_atomica(tmp_path):
    ruta = tmp_path / "estacion" / digimon.NOMBRE_ASOCIACION
    n = digimon.guardar_asociacion(str(ruta), {"20-" + HID_A: MON_2, "20-" + HID_B: MON_1,
                                               "basura": MON_1, "20-" + HID_A + "x": "no"},
                                   "prueba", "2026-12-09T00:00:00")
    assert n == 2
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    assert datos["formato"] == 1
    assert datos["asociaciones"] == {"20-" + HID_A: MON_2, "20-" + HID_B: MON_1}
    assert not (tmp_path / "estacion" / (digimon.NOMBRE_ASOCIACION + ".tmp")).exists()


def test_guardar_asociacion_vacia_se_rechaza(tmp_path):
    with pytest.raises(ValueError):
        digimon.guardar_asociacion(str(tmp_path / "a.json"), {"basura": "x"}, "prueba", "f")
    assert not (tmp_path / "a.json").exists()


class _Escritor:
    def __init__(self):
        self.valores = {}

    def existe(self):
        return bool(self.valores)

    def leer(self):
        return {n: (v, "String") for n, v in self.valores.items()}

    def escribir(self, nombre, dato):
        self.valores[nombre] = dato


def _ejecutar(tmp_path, toques):
    monitores = [SimpleNamespace(rect=(0, 0, 1, 1), interfaz=MON_1),
                 SimpleNamespace(rect=(1, 0, 2, 1), interfaz=MON_2)]
    cola = list(toques)
    return at.ejecutar(es_admin=lambda: True, listar_monitores=lambda: monitores,
                       pedir_toque=lambda m, ex, t: cola.pop(0),
                       escritor=_Escritor(), ruta_respaldo=str(tmp_path / digimon.NOMBRE_RESPALDO),
                       log=lambda *a, **k: None)


def test_herramienta_completa_guarda_la_asociacion_junto_al_respaldo(tmp_path):
    assert _ejecutar(tmp_path, [HID_B, HID_A]) == at.COMPLETO
    datos = json.loads((tmp_path / digimon.NOMBRE_ASOCIACION).read_text(encoding="utf-8"))
    assert datos["asociaciones"] == {"20-" + HID_B: MON_1, "20-" + HID_A: MON_2}
    assert datos["origen"] == "asociar-tactiles"


def test_herramienta_incompleta_no_reemplaza_la_asociacion_guardada(tmp_path):
    previa = tmp_path / digimon.NOMBRE_ASOCIACION
    previa.write_text('{"formato": 1, "previa": true}', encoding="utf-8")
    assert _ejecutar(tmp_path, [HID_A, None]) == at.INCOMPLETO
    assert json.loads(previa.read_text(encoding="utf-8")) == {"formato": 1, "previa": True}


# ── funciones puras de PowerShell ───────────────────────────────────────────

def _puras(cuerpo: str):
    orden = (f". '{ESTACION / '_fijar_tactiles_puras.ps1'}'; $ErrorActionPreference='Stop'; "
             + cuerpo)
    salida = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", orden],
                            capture_output=True, text=True, timeout=120)
    assert salida.returncode == 0, salida.stderr
    return json.loads(salida.stdout)


def _lit(texto):
    return "'" + texto.replace("'", "''") + "'"


@CON_POWERSHELL
def test_puras_instancia_pnp_desde_el_nombre_del_valor():
    # -InputObject: por la tubería, Windows PowerShell 5.1 descarta los $null y
    # un arreglo con un solo valor queda como valor suelto (pwsh no).
    r = _puras(f"ConvertTo-Json -Compress -InputObject @((ConvertTo-InstanciaPnp {_lit('20-' + HID_A)}), "
               f"(ConvertTo-InstanciaPnp {_lit(HID_A)}), "
               f"(ConvertTo-InstanciaPnp 'x'))")
    assert r == ["HID\\VID_27C0&PID_0859&MI_00&COL01\\8&2EB0752&0&0000", None, None]


@CON_POWERSHELL
def test_puras_diferencias_sin_distinguir_mayusculas_y_solo_de_la_asociacion():
    na, nb = _lit("20-" + HID_A), _lit("20-" + HID_B)
    r = _puras(
        f"$e=@{{}}; $e[{na}]={_lit(MON_2)}; $e[{nb}]={_lit(MON_1)}; "
        f"$cruzado=@{{}}; $cruzado[{na}]={_lit(MON_1)}; $cruzado[{nb}]={_lit(MON_2)}; $cruzado['otro']='z'; "
        f"$bien=@{{}}; $bien[{na}]={_lit(MON_2.upper())}; $bien[{nb}]={_lit(MON_1)}; $bien['otro']='z'; "
        f"$falta=@{{}}; $falta[{na}]={_lit(MON_2)}; "
        "@{c=(Get-DiferenciasAsociacion $e $cruzado).Count; b=(Get-DiferenciasAsociacion $e $bien).Count; "
        "f=(Get-DiferenciasAsociacion $e $falta)} | ConvertTo-Json -Compress")
    assert r["c"] == 2 and r["b"] == 0
    assert r["f"] == ["20-" + HID_B]


@CON_POWERSHELL
def test_puras_mismo_digimon_y_json_ida_y_vuelta():
    na = _lit("20-" + HID_A)
    r = _puras(
        f"$a=@{{}}; $a[{na}]={_lit(MON_1)}; $b=@{{}}; $b[{na}]={_lit(MON_1.lower())}; "
        f"$c=@{{}}; $c[{na}]={_lit(MON_2)}; "
        "$j=ConvertTo-AsociacionJson $a 'prueba' 'f'; $v=ConvertFrom-AsociacionJson $j; "
        "$malo=$false; try { ConvertFrom-AsociacionJson '{\"formato\":2,\"asociaciones\":{}}' } catch { $malo=$true }; "
        "$vacio=$false; try { ConvertFrom-AsociacionJson '{\"formato\":1,\"asociaciones\":{\"x\":\"y\"}}' } catch { $vacio=$true }; "
        "@{ab=(Test-MismoDigimon $a $b); ac=(Test-MismoDigimon $a $c); n=$v.Count; malo=$malo; vacio=$vacio} "
        "| ConvertTo-Json -Compress")
    assert r == {"ab": True, "ac": False, "n": 1, "malo": True, "vacio": True}


@CON_POWERSHELL
def test_puras_tactil_deshabilitado_por_codigo_22():
    r = _puras(
        "@((Test-TactilDeshabilitado ([pscustomobject]@{ConfigManagerErrorCode=22})), "
        "(Test-TactilDeshabilitado ([pscustomobject]@{Problem='CM_PROB_DISABLED'})), "
        "(Test-TactilDeshabilitado ([pscustomobject]@{ConfigManagerErrorCode=0; Problem='CM_PROB_NONE'})), "
        "(Test-TactilDeshabilitado $null)) | ConvertTo-Json -Compress")
    assert r == [True, True, False, False]


@CON_POWERSHELL
def test_parser_sin_errores():
    archivos = ["fijar_tactiles.ps1", "_fijar_tactiles_puras.ps1", "06_asociar_tactiles.ps1",
                "06_revertir_asociar_tactiles.ps1"]
    rutas = [str(ESTACION / a) for a in archivos] + [str(INSTALADOR / "estacion_setup.ps1")]
    lista = ",".join(_lit(r) for r in rutas)
    orden = (f"$n=0; foreach($f in @({lista})){{$t=$null;$e=$null;"
             "[void][System.Management.Automation.Language.Parser]::ParseFile($f,[ref]$t,[ref]$e);"
             "$n+=$e.Count}; $n")
    salida = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", orden],
                            capture_output=True, text=True, timeout=120)
    assert salida.stdout.strip() == "0", salida.stdout + salida.stderr


# ── texto de los scripts y del Setup ────────────────────────────────────────

def test_texto_puras_sin_efectos():
    cuerpo = _ps("_fijar_tactiles_puras.ps1")
    for prohibido in ("Set-ItemProperty", "SetValue", "Disable-PnpDevice", "Enable-PnpDevice",
                      "Get-PnpDevice", "Set-Content", "Remove-Item", "Write-Log", "Register-ScheduledTask"):
        assert prohibido not in cuerpo, prohibido


def test_texto_fijar_tactiles_calma_ciclos_rescate_mutex_y_finally():
    t = _ps("fijar_tactiles.ps1")
    assert "$SegundosCalma = 20" in t and "$TopeCalmaS = 180" in t
    assert "$Ciclos = 3" in t and "$VigilanciaS = 60" in t
    assert "Global\\EspecifikaAutoclaveFijarTactiles" in t and "AbandonedMutexException" in t
    assert "Test-TactilDeshabilitado" in t                     # rescate antes del mutex
    assert t.index("Test-TactilDeshabilitado (Get-Tactil") < t.index("New-Object System.Threading.Mutex")
    restart = t[t.index("function Restart-Tactiles"):t.index("function Wait-Vigilancia")]
    restart = restart.split("#>", 1)[1]                          # sin la ayuda
    assert "finally" in restart and restart.index("Disable-PnpDevice") < restart.index("finally") \
        < restart.index("Enable-PnpDevice")
    assert "asociacion_tactiles.json" in t and "fijar_tactiles.log" in t
    assert "DeleteValue" not in t                              # nunca borra valores de Digimon
    assert t.rstrip().endswith("exit 0")


def test_texto_paso_06_guarda_e_instala_tarea_unica():
    t = _ps("06_asociar_tactiles.ps1")
    assert "[switch]$SoloTarea" in t
    assert "New-ScheduledTaskTrigger -AtLogOn" in t and "PT15S" in t
    assert "-AtStartup" not in t                               # un solo disparador
    assert "-MultipleInstances IgnoreNew" in t and "New-TimeSpan -Minutes 20" in t
    assert "-UserId 'SYSTEM'" in t and "fijar_tactiles.ps1" in t
    assert "'Autoclave - Fijar tactil'" in t                   # quita la tarea manual anterior
    assert "Save-AsociacionTactiles" in t and "Update-TareaFijarTactiles" in t
    # -SoloTarea no abre herramienta ni guarda asociacion
    solo = t[t.index("if ($SoloTarea) {"):t.index("# Monitores conectados")]
    assert "Save-AsociacionTactiles" not in solo and "Start-Process" not in solo


def test_texto_revertir_06_quita_tarea_y_asociacion():
    t = _ps("06_revertir_asociar_tactiles.ps1")
    i_tarea = t.index("Unregister-ScheduledTask -TaskName $NombreTareaTactiles")
    assert i_tarea < t.index("$resp = Read-Respaldo $Paso")    # aunque no haya respaldo de Digimon
    assert "asociacion_tactiles.json" in t and "'TareaTactiles'" in t


def test_puente_y_setup():
    puente = _ps("estacion_setup.ps1", INSTALADOR)
    assert "[switch]$SoloTarea" in puente and "& $ruta -SoloTarea" in puente
    iss = (INSTALADOR / "autoclave.iss").read_text(encoding="utf-8-sig")
    for archivo in ("_fijar_tactiles_puras.ps1", "fijar_tactiles.ps1"):
        assert f'Source: "..\\estacion\\{archivo}"; DestDir: "{{app}}\\estacion"' in iss
    proc = iss[iss.index("procedure RenovarTareaTactiles;"):iss.index("procedure RepararEstacion;")]
    assert "AsociacionesTactiles < 0" in proc and "'Paso06'" in proc and "' -SoloTarea'" in proc
    assert iss.count("RenovarTareaTactiles;") >= 3             # definicion + Reparar + instalacion
