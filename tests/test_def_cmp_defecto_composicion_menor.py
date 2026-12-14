"""DEF-CMP (14-dic, SN260003): la asignación por defecto del equipo se compacta
en la instalación con la composición base (32 DO). Al confirmar después una
composición con un solo módulo DO, sus funciones en DO 17-32 ya no tienen
puerto y la lectura la daba por dañada: configuracion_bloqueada, sin
Reasignación ni Restaurar fábrica. Ahora:

- las funciones que el equipo no usa en un puerto inexistente quedan «Sin
  puerto» al leer el defecto;
- las que usa conservan su puerto (falla cerrada): el defecto sigue legible y
  la asignación vigente queda en CONFIGURACION_INVALIDA hasta reasignarlas;
- un puerto que no existe ni en la base sigue invalidando el defecto."""

import json

import pytest

from autoclave.backend.context import BackendContext
from autoclave.core.runtime import asignacion_io as aio
from autoclave.core.runtime import compactacion_io as cio
from autoclave.core.runtime import composicion_modulos as cm
from autoclave.core.runtime import instalacion_io as iio

pytestmark = pytest.mark.req("CMP-12")

CAP_UN_DO = {"DI": 16, "DO": 16, "AI_TEMP": 6, "AI_PRES": 16}


@pytest.fixture(autouse=True)
def _limpio():
    aio.restablecer_memoria_fabrica_codigo()
    aio.fijar_capacidad(None)
    aio.fijar_habilitadas(None)
    cm.fijar_vigente(None)
    yield
    aio.restablecer_memoria_fabrica_codigo()
    aio.fijar_capacidad(None)
    aio.fijar_habilitadas(None)
    cm.fijar_vigente(None)


def _io_laboratorio():
    """Equipo de laboratorio de una puerta simple: 13 DO (las 12 primeras de
    fábrica y el buzzer), todas las DI y analógicas de fábrica."""
    fab = aio.fabrica_codigo()
    do = sorted(fab["DO"], key=lambda f: fab["DO"][f])
    return {"DO": do[:12] + ["buzer_alarma"], "DI": list(fab["DI"]), "AI": list(fab["AI"])}


def _instalar(carpeta):
    io = _io_laboratorio()
    plan = iio.planear(io, carpeta, False, fabrica=aio.fabrica_codigo(), uso_previo=lambda: False)
    assert plan.ok and plan.compactar
    iio.aplicar(plan, carpeta, fabrica=aio.fabrica_codigo())
    return io


def _un_do():
    base = cm.base()
    esclavos = list(base["esclavos"])
    esclavos.remove("GXXAX00A0")
    return {"principal": base["principal"], "esclavos": esclavos}


def test_defecto_compactado_se_lee_con_un_solo_modulo_do(tmp_path):
    io = _instalar(tmp_path)
    defecto_base = cio.ArchivoDefectoEquipo(tmp_path / cio.NOMBRE_ARCHIVO).leer()
    assert max(defecto_base["DO"].values()) > 16        # compactado para 32 DO

    aio.fijar_habilitadas(cio.claves_habilitadas(io, aio.fabrica_codigo()))
    aio.fijar_capacidad(CAP_UN_DO)
    defecto = cio.ArchivoDefectoEquipo(tmp_path / cio.NOMBRE_ARCHIVO).leer()   # no lanza

    usadas = set(io["DO"])
    for f, p in defecto["DO"].items():
        if f in usadas:
            assert p == defecto_base["DO"][f]             # nunca se mueve una usada
        elif defecto_base["DO"][f] > 16:
            assert p is aio.SIN_PUERTO                    # no usada fuera: sin puerto
        else:
            assert p == defecto_base["DO"][f]
    assert defecto["DO"]["buzer_alarma"] == 25


def test_la_vigente_sigue_bloqueando_por_las_usadas_fuera_de_rango(tmp_path):
    io = _instalar(tmp_path)
    aio.fijar_habilitadas(cio.claves_habilitadas(io, aio.fabrica_codigo()))
    aio.fijar_capacidad(CAP_UN_DO)
    defecto = cio.ArchivoDefectoEquipo(tmp_path / cio.NOMBRE_ARCHIVO).leer()
    with pytest.raises(aio.ErrorAsignacion) as e:
        aio.vigente(defecto, aio.ArchivoAsignacion(tmp_path / aio.NOMBRE_ARCHIVO))
    fuera = {x["funcion"] for x in e.value.errores}
    assert {x["codigo"] for x in e.value.errores} == {"puerto_inexistente"}
    assert "buzer_alarma" in fuera
    usadas = {aio.clave("DO", f) for f in io["DO"]} | set(io["DO"])
    assert fuera <= usadas                               # solo funciones usadas


def test_sin_habilitadas_no_libera_ni_bloquea_el_defecto(tmp_path):
    """Sin saber qué usa el equipo no se libera nada (falla cerrada), pero el
    defecto sigue legible: el bloqueo queda en la asignación vigente."""
    _instalar(tmp_path)
    aio.fijar_capacidad(CAP_UN_DO)
    defecto = cio.ArchivoDefectoEquipo(tmp_path / cio.NOMBRE_ARCHIVO).leer()
    assert all(p is not aio.SIN_PUERTO for p in defecto["DO"].values())


def test_puerto_fuera_de_la_base_sigue_invalidando_el_defecto(tmp_path):
    _instalar(tmp_path)
    ruta = tmp_path / cio.NOMBRE_ARCHIVO
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    datos["asignacion"]["DO"]["buzer_alarma"] = 40
    ruta.write_text(json.dumps(datos), encoding="utf-8")
    with pytest.raises(aio.ErrorAsignacion) as e:
        cio.ArchivoDefectoEquipo(ruta).leer()
    assert any(x["codigo"] == "puerto_inexistente" for x in e.value.errores)


def test_arranque_tras_confirmar_un_do_no_queda_con_el_defecto_danado(tmp_path, monkeypatch):
    """Caso SN260003 completo: instalación compactada, composición confirmada
    con un DO y asignación guardada con las no usadas «Sin puerto». El
    arranque carga el defecto y bloquea solo por las usadas a reasignar."""
    import autoclave.backend.server  # noqa: F401  (server_reasignacion lo necesita cargado)
    import autoclave.backend.server_reasignacion as sr
    datos = tmp_path / "data"
    datos.mkdir()
    io = _instalar(datos)
    claves = cio.claves_habilitadas(io, aio.fabrica_codigo())
    # confirmación de la composición (como _guardar_composicion_y_reiniciar)
    aio.fijar_habilitadas(claves)
    defecto = cio.ArchivoDefectoEquipo(datos / cio.NOMBRE_ARCHIVO).leer()
    guardada, _ = aio.vigente(defecto, aio.ArchivoAsignacion(datos / aio.NOMBRE_ARCHIVO))
    guardada, liberadas = sr.liberar_no_usadas(guardada, CAP_UN_DO)
    assert liberadas
    aio.ArchivoAsignacion(datos / aio.NOMBRE_ARCHIVO).guardar(
        aio.cambios_respecto_a(defecto, guardada), "ing", [])
    cm.ArchivoComposicion(datos / cm.NOMBRE_ARCHIVO).guardar(_un_do(), "ing", "opciones")

    monkeypatch.setattr(BackendContext, "_fijar_funciones_habilitadas",
                        lambda self: aio.fijar_habilitadas(claves))
    ctx = BackendContext()
    ctx.cargar_asignacion_io(archivo=aio.ArchivoAsignacion(datos / aio.NOMBRE_ARCHIVO))

    assert "por defecto" not in ctx.motivo_asignacion
    assert ctx.motivo_asignacion.startswith("Asignación de E/S inválida")
    assert {e["codigo"] for e in ctx.errores_asignacion} == {"puerto_inexistente"}
    assert ctx.alarm_manager.activas()[0].codigo == "CONFIGURACION_INVALIDA"
    # la base de la reasignación es el defecto con las no usadas liberadas
    assert ctx.asignacion_fabrica["DO"]["buzer_alarma"] == 25
