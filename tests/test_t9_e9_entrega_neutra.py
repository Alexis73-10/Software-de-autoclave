"""D9-7 (tanda 9, E9): la entrega no lleva datos precargados del banco.

- `config/correo.json` empaquetado = plantilla neutra (sin destinatarios; COR,
  3-dic: el único remitente es el verificado de Especifika en Brevo);
- de `cycles/` solo va `cycles/factory/` (ni `user/` ni `defecto/`);
- `tools/verificar_entrega_neutra.py <dist>` falla (salida 1) si algo de eso no
  se cumple, y también si la calibración no es la neutra (D8-3.18)."""
import json
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
CONFIG = RAIZ / "src" / "autoclave" / "config"
CICLOS = RAIZ / "src" / "autoclave" / "cycles"
CORREO_NEUTRO = CONFIG / "plantillas" / "correo_neutro.json"
VERIFICADOR = RAIZ / "tools" / "verificar_entrega_neutra.py"
SPECS = ("Autoclave.spec", "AutoclaveBackend.spec", "AutoclaveSettings.spec")


# ── plantilla de correo ──────────────────────────────────────────────────────

REMITENTE_ESPECIFIKA = "ciclos@notificaciones.especifika.com"


def test_plantilla_correo_solo_con_el_remitente_de_especifika():
    datos = json.loads(CORREO_NEUTRO.read_text(encoding="utf-8"))
    assert datos["proveedor"] == "brevo"
    assert datos["remitente"] == REMITENTE_ESPECIFIKA
    assert datos["destinos"] == []
    # ninguna dirección fuera de las de Especifika (remitente y «responder a»)
    texto = CORREO_NEUTRO.read_text(encoding="utf-8")
    assert all(d.endswith("especifika.com")
               for d in (datos.get("remitente"), datos.get("responder_a")))
    assert "clave" not in {k.lower() for k in datos} and "contrasena" not in texto


def test_plantilla_correo_se_lee_sin_destinatarios_ni_clave(tmp_path):
    from autoclave.ui_qml.exportacion import config_correo
    cfg = config_correo.cargar(CORREO_NEUTRO, clave=lambda: None,
                               ruta_equipo=tmp_path / "no_existe.json")
    assert cfg.remitente == REMITENTE_ESPECIFIKA and cfg.destinos == []
    # sin clave de Brevo (la carga el ingeniero en el equipo): sin configurar
    assert not cfg.configurado


# ── .spec ────────────────────────────────────────────────────────────────────

def test_specs_solo_empaquetan_cycles_factory():
    for nombre in SPECS:
        spec = (RAIZ / "packaging" / nombre).read_text(encoding="utf-8")
        assert "('src/autoclave/cycles/factory', 'autoclave/cycles/factory')" in spec, nombre
        assert "('src/autoclave/cycles', 'autoclave/cycles')" not in spec, nombre


def test_specs_empaquetan_el_correo_neutro_y_vigilan_ciclos():
    for nombre in SPECS:
        spec = (RAIZ / "packaging" / nombre).read_text(encoding="utf-8")
        assert "plantillas/correo_neutro.json" in spec, nombre
        # el propio build falla si se cuela algo de cycles/ que no sea factory
        assert "autoclave/cycles/factory/" in spec and "SystemExit" in spec, nombre


# ── verificador ──────────────────────────────────────────────────────────────

def _verificar(dist):
    return subprocess.run([sys.executable, str(VERIFICADOR), str(dist)],
                          capture_output=True, text=True)


def _dist(tmp_path, correo=None, extra_ciclos=(), sin_fabrica=False, calib_modbus=None):
    raiz = tmp_path / "Autoclave"
    interno = raiz / "_internal" / "autoclave"
    (interno / "config").mkdir(parents=True)
    if correo is not False:
        (interno / "config" / "correo.json").write_bytes(
            correo if correo is not None else CORREO_NEUTRO.read_bytes())
    # T20-03: sin calibration.yaml (calibración serial retirada; el
    # verificador falla si la compilación la trae)
    # Revisión R de la tanda 19 (V19-s2-01): el compilado real lleva también
    # la calibración del enlace Modbus y el verificador falla si falta.
    (interno / "config" / "calibration_modbus.yaml").write_bytes(
        calib_modbus if calib_modbus is not None else (CONFIG / "calibration_modbus.yaml").read_bytes())
    # Instalación por automatización: el verificador exige un K_t de transporte
    # v2 que no sea el de prueba (§7.1); aquí uno cualquiera distinto de él.
    (raiz / "_internal" / "config").mkdir(parents=True, exist_ok=True)
    (raiz / "_internal" / "config" / "activacion_transporte.json").write_text(
        json.dumps({"version": 2, "transporte": "ab" * 32, "huella_maestro": "00000000"}),
        encoding="utf-8")
    fab = interno / "cycles" / "factory"
    fab.mkdir(parents=True)
    if not sin_fabrica:
        for f in (CICLOS / "factory").glob("*.json"):
            (fab / f.name).write_bytes(f.read_bytes())
    for rel in extra_ciclos:
        destino = interno / "cycles" / rel
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text("{}", encoding="utf-8")
    return raiz


def test_verificador_rechaza_calibracion_de_banco(tmp_path):
    # Tanda 20 (T20-03; V20-s2-02): migrada a la calibración Modbus (la serial
    # se retiró); una calibración no neutra sigue haciendo fallar la entrega.
    banco = (CONFIG / "calibration_modbus.yaml").read_text(encoding="utf-8").replace(
        "offset: 0.0", "offset: 1.5", 1).encode("utf-8")
    r = _verificar(_dist(tmp_path, calib_modbus=banco))
    assert r.returncode == 1


def test_verificador_acepta_entrega_neutra(tmp_path):
    r = _verificar(_dist(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "OK" in r.stdout


def test_verificador_rechaza_correo_del_banco(tmp_path):
    # un remitente propio del banco o de un sitio no va en la entrega
    datos = json.loads(CORREO_NEUTRO.read_text(encoding="utf-8"))
    datos["remitente"] = "equipo.banco@gmail.com"
    r = _verificar(_dist(tmp_path, correo=json.dumps(datos).encode("utf-8")))
    assert r.returncode == 1 and "remitente" in r.stdout


def test_verificador_rechaza_correo_distinto_de_la_plantilla(tmp_path):
    r = _verificar(_dist(tmp_path, correo=(CONFIG / "correo.json").read_bytes()
                         .replace(b"Especifika\"", b"Banco\"")))
    assert r.returncode == 1 and "correo" in r.stdout


def test_verificador_rechaza_correo_con_destinatario_aunque_no_tenga_remitente(tmp_path):
    datos = json.loads(CORREO_NEUTRO.read_text(encoding="utf-8"))
    datos["destinos"] = [{"nombre": "X", "correo": "x@ejemplo.com"}]
    r = _verificar(_dist(tmp_path, correo=json.dumps(datos).encode("utf-8")))
    assert r.returncode == 1


def test_verificador_rechaza_si_falta_el_correo(tmp_path):
    assert _verificar(_dist(tmp_path, correo=False)).returncode == 1


def test_verificador_rechaza_cycles_user(tmp_path):
    r = _verificar(_dist(tmp_path, extra_ciclos=("user/bowe_dick.json",)))
    assert r.returncode == 1 and "user" in r.stdout


def test_verificador_rechaza_cycles_defecto(tmp_path):
    assert _verificar(_dist(tmp_path, extra_ciclos=("defecto/1.json",))).returncode == 1


def test_verificador_rechaza_archivo_suelto_en_cycles(tmp_path):
    assert _verificar(_dist(tmp_path, extra_ciclos=("suelto.json",))).returncode == 1


def test_verificador_rechaza_sin_programas_de_fabrica(tmp_path):
    assert _verificar(_dist(tmp_path, sin_fabrica=True)).returncode == 1


def test_verificador_sin_argumentos_sale_con_2():
    r = subprocess.run([sys.executable, str(VERIFICADOR)], capture_output=True, text=True)
    assert r.returncode == 2
