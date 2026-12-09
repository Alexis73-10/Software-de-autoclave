# Actualización silenciosa con paquete firmado (ASI): núcleo puro.
import base64
import json
import zipfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization as _ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from autoclave.core.runtime import actualizacion as act
from autoclave.core.runtime import firma_actualizacion as firma
from autoclave.core.runtime import paquete_actualizacion as pa

_PRIVADA = Ed25519PrivateKey.generate()
_PUBLICA = _PRIVADA.public_key().public_bytes(_ser.Encoding.Raw, _ser.PublicFormat.Raw)
V_NUEVA = "1.0.0-beta.20"
V_INST = "1.0.0-beta.19"


@pytest.fixture(autouse=True)
def _clave(monkeypatch):
    monkeypatch.setattr(firma, "CLAVE_PUBLICA_HEX", _PUBLICA.hex())


def _firmar(carpeta: Path, privada=None):
    mensaje = (carpeta / act.ARCHIVO_SUMAS).read_bytes()
    sello = (privada or _PRIVADA).sign(mensaje)
    (carpeta / firma.ARCHIVO_FIRMA).write_text(base64.b64encode(sello).decode() + "\n")


def _programa(tmp_path) -> Path:
    p = tmp_path / "dist" / "Autoclave"
    (p / "_internal" / "sub").mkdir(parents=True)
    (p / "Autoclave.exe").write_bytes(b"exe nuevo")
    (p / "_internal" / "lib.dll").write_bytes(b"dll" * 1000)
    (p / "_internal" / "sub" / "datos.txt").write_text("hola")
    return p


def _usb(tmp_path, version=V_NUEVA, firmar=True, **kw) -> Path:
    usb = tmp_path / "usb"
    usb.mkdir(parents=True, exist_ok=True)
    z, m = pa.crear_paquete(_programa(tmp_path), version, usb, **kw)
    lineas = [f"{act.sha256_archivo(z)} *{z.name}", f"{act.sha256_archivo(m)} *{m.name}"]
    (usb / act.ARCHIVO_SUMAS).write_text("\n".join(lineas) + "\n")
    if firmar:
        _firmar(usb)
    return usb


def test_crear_paquete_y_manifiesto(tmp_path):
    usb = _usb(tmp_path)
    m = json.loads((usb / pa.nombre_manifiesto(V_NUEVA)).read_text())
    assert m["version"] == V_NUEVA and m["requiere_setup"] is False
    assert set(m["archivos"]) == {"Autoclave.exe", "_internal/lib.dll", "_internal/sub/datos.txt"}
    with zipfile.ZipFile(usb / pa.nombre_paquete(V_NUEVA)) as z:
        assert sorted(z.namelist()) == sorted(m["archivos"])


def test_candidatos_ok_y_rechazos(tmp_path):
    usb = _usb(tmp_path)
    [c] = pa.candidatos_en(usb, V_INST)
    assert c["estado"] == "ok" and c["version"] == V_NUEVA and c["relacion"] == "nueva"
    [c] = pa.candidatos_en(usb, "1.0.0-beta.21")
    assert c["estado"] == "version_anterior"
    [c] = pa.candidatos_en(usb, V_NUEVA)
    assert c["estado"] == "ok" and c["relacion"] == "igual"


def test_candidato_sin_firma_o_firma_ajena(tmp_path):
    usb = _usb(tmp_path, firmar=False)
    assert pa.candidatos_en(usb, V_INST)[0]["estado"] == "sin_firma"
    _firmar(usb, Ed25519PrivateKey.generate())
    assert pa.candidatos_en(usb, V_INST)[0]["estado"] == "firma_invalida"


def test_requiere_setup_y_version_minima(tmp_path):
    usb = _usb(tmp_path, requiere_setup=True)
    assert pa.candidatos_en(usb, V_INST)[0]["estado"] == "requiere_setup"
    usb2 = _usb(tmp_path / "b", version_minima="1.0.0-beta.19")
    assert pa.candidatos_en(usb2, "1.0.0-beta.18")[0]["estado"] == "requiere_setup"
    assert pa.candidatos_en(usb2, "1.0.0-beta.19")[0]["estado"] == "ok"


def test_manifiesto_alterado_se_rechaza(tmp_path):
    usb = _usb(tmp_path)
    ruta = usb / pa.nombre_manifiesto(V_NUEVA)
    ruta.write_text(ruta.read_text().replace('"requiere_setup": false', '"requiere_setup": true'))
    assert pa.candidatos_en(usb, V_INST)[0]["estado"] == "suma_distinta"


def test_preparar_extrae_y_deja_meta(tmp_path):
    usb = _usb(tmp_path)
    datos = tmp_path / "datos"
    avance = []
    m = pa.preparar(usb, pa.nombre_paquete(V_NUEVA), V_INST, datos, progreso=avance.append)
    nuevo = datos / "actualizacion" / "nuevo"
    assert (nuevo / "Autoclave.exe").read_bytes() == b"exe nuevo"
    assert (nuevo / "_internal" / "sub" / "datos.txt").read_text() == "hola"
    assert (nuevo / "_asi" / act.ARCHIVO_SUMAS).exists()
    assert not (datos / "actualizacion" / pa.NOMBRE_PAQUETE_LOCAL).exists()
    assert avance[-1] == 1.0 and avance == sorted(avance)
    assert m["version"] == V_NUEVA
    # segunda verificación sobre lo extraído
    assert pa.verificar_carpeta(nuevo, V_INST)["version"] == V_NUEVA


def test_preparar_zip_alterado_no_deja_nada(tmp_path):
    usb = _usb(tmp_path)
    z = usb / pa.nombre_paquete(V_NUEVA)
    z.write_bytes(z.read_bytes() + b"x")
    with pytest.raises(pa.ErrorPaquete) as e:
        pa.preparar(usb, z.name, V_INST, tmp_path / "datos")
    assert e.value.codigo == "suma_distinta"
    assert not (tmp_path / "datos" / "actualizacion" / "nuevo").exists()


def _zip_a_mano(tmp_path, entradas: dict, manifiesto_archivos: dict) -> Path:
    """USB con un zip arbitrario y un manifiesto firmado (simula un paquete
    malicioso firmado por error: la extracción igual debe rechazarlo)."""
    usb = tmp_path / "usb_mano"
    usb.mkdir()
    z = usb / pa.nombre_paquete(V_NUEVA)
    with zipfile.ZipFile(z, "w") as zz:
        for nombre, datos in entradas.items():
            zz.writestr(nombre, datos)
    m = {"formato": 1, "producto": "Autoclave", "version": V_NUEVA, "version_minima": None,
         "requiere_setup": False, "total_bytes": 100, "archivos": manifiesto_archivos}
    mr = usb / pa.nombre_manifiesto(V_NUEVA)
    mr.write_text(json.dumps(m))
    (usb / act.ARCHIVO_SUMAS).write_text(
        f"{act.sha256_archivo(z)} *{z.name}\n{act.sha256_archivo(mr)} *{mr.name}\n")
    _firmar(usb)
    return usb


def _sha(b):
    import hashlib
    return hashlib.sha256(b).hexdigest()


def test_extraccion_rechaza_ruta_fuera(tmp_path):
    usb = _zip_a_mano(tmp_path, {"../fuera.txt": b"x", "Autoclave.exe": b"e"},
                      {"Autoclave.exe": _sha(b"e")})
    with pytest.raises(pa.ErrorPaquete) as e:
        pa.preparar(usb, pa.nombre_paquete(V_NUEVA), V_INST, tmp_path / "datos")
    assert e.value.codigo == "contenido_invalido"
    assert not (tmp_path / "datos" / "actualizacion" / "fuera.txt").exists()


def test_extraccion_rechaza_archivo_que_falta(tmp_path):
    usb = _zip_a_mano(tmp_path, {"Autoclave.exe": b"e"},
                      {"Autoclave.exe": _sha(b"e"), "b.dll": _sha(b"b")})
    with pytest.raises(pa.ErrorPaquete) as e:
        pa.preparar(usb, pa.nombre_paquete(V_NUEVA), V_INST, tmp_path / "datos")
    assert e.value.codigo == "contenido_incompleto"


def test_manifiesto_con_ruta_insegura_es_invalido(tmp_path):
    usb = _zip_a_mano(tmp_path, {"Autoclave.exe": b"e"},
                      {"Autoclave.exe": _sha(b"e"), "C:/x.dll": _sha(b"b")})
    assert pa.candidatos_en(usb, V_INST)[0]["estado"] == "manifiesto_invalido"


def test_verificar_carpeta_detecta_cambio_y_archivo_extra(tmp_path):
    usb = _usb(tmp_path)
    datos = tmp_path / "datos"
    pa.preparar(usb, pa.nombre_paquete(V_NUEVA), V_INST, datos)
    nuevo = datos / "actualizacion" / "nuevo"
    (nuevo / "colado.dll").write_bytes(b"malo")
    with pytest.raises(pa.ErrorPaquete) as e:
        pa.verificar_carpeta(nuevo)
    assert e.value.codigo == "contenido_invalido"
    (nuevo / "colado.dll").unlink()
    (nuevo / "Autoclave.exe").write_bytes(b"cambiado")
    with pytest.raises(pa.ErrorPaquete) as e:
        pa.verificar_carpeta(nuevo)
    assert e.value.codigo == "suma_distinta"


def test_verificar_carpeta_sin_firma(tmp_path):
    usb = _usb(tmp_path)
    datos = tmp_path / "datos"
    pa.preparar(usb, pa.nombre_paquete(V_NUEVA), V_INST, datos)
    nuevo = datos / "actualizacion" / "nuevo"
    (nuevo / "_asi" / firma.ARCHIVO_FIRMA).unlink()
    with pytest.raises(pa.ErrorPaquete) as e:
        pa.verificar_carpeta(nuevo)
    assert e.value.codigo == "sin_firma"


def test_pedido_pendiente_y_vencido(tmp_path):
    datos = tmp_path / "datos"
    m = {"version": V_NUEVA}
    pa.escribir_pedido_aplicar(datos, m, V_INST, "ing", ahora=1000.0)
    assert pa.aplicacion_pendiente(datos, ahora=1000.0 + 60)["version_nueva"] == V_NUEVA
    assert pa.aplicacion_pendiente(datos, ahora=1000.0 + pa.TOPE_PENDIENTE_S + 1) is None
    assert pa.vencer_pedido(datos) is True
    assert pa.aplicacion_pendiente(datos, ahora=1001.0) is None


def test_ruta_segura():
    assert pa.ruta_segura("a/b.txt") == "a/b.txt"
    assert pa.ruta_segura("a\\b.txt") == "a/b.txt"
    for malo in ("", "/abs", "../x", "a/../../x", "C:/x", "a\x00b"):
        assert pa.ruta_segura(malo) is None


def test_comprobar_paquete_relee_cada_archivo(tmp_path):
    usb = _usb(tmp_path)
    z, m = usb / pa.nombre_paquete(V_NUEVA), usb / pa.nombre_manifiesto(V_NUEVA)
    assert pa.comprobar_paquete(z, m)["version"] == V_NUEVA
    datos = json.loads(m.read_text())
    datos["archivos"]["Autoclave.exe"] = "0" * 64
    m.write_text(json.dumps(datos))
    with pytest.raises(pa.ErrorPaquete):
        pa.comprobar_paquete(z, m)


def test_compilar_entrega_agrega_el_paquete_a_las_sumas(tmp_path):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "entrega"))
    import compilar_entrega as ce
    c = tmp_path / "entrega"
    _programa(tmp_path).rename(c / "Autoclave") if c.mkdir() is None else None
    usb = c / "usb"
    usb.mkdir()
    ctx = ce.Contexto(tmp_path, V_NUEVA, "1", "2026-12-09", "py", "iscc", carpeta=c,
                      paquete_version_minima="1.0.0-beta.18")
    lineas = ce.paso_paquete_actualizacion(ctx, usb)
    assert [l.split(" *")[1] for l in lineas] == [pa.nombre_paquete(V_NUEVA),
                                                   pa.nombre_manifiesto(V_NUEVA)]
    m = json.loads((usb / pa.nombre_manifiesto(V_NUEVA)).read_text())
    assert m["version_minima"] == "1.0.0-beta.18" and m["requiere_setup"] is False


def test_limpiar_sobrante_solo_sin_pedido(tmp_path):
    nuevo = act.carpeta_pedido(tmp_path) / pa.SUBCARPETA_NUEVO
    nuevo.mkdir(parents=True)
    pa.escribir_pedido_aplicar(tmp_path, {"version": V_NUEVA}, V_INST, "ing")
    pa.limpiar_sobrante(tmp_path)
    assert nuevo.exists()
    pa.borrar_preparacion(tmp_path)
    nuevo.mkdir(parents=True)
    pa.limpiar_sobrante(tmp_path)
    assert not nuevo.exists()
