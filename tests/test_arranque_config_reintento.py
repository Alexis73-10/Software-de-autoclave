"""Ajuste 27-nov: fallo intermitente del arranque en «Cargando configuración».

- La etapa se reintenta ante fallos que pueden ser pasajeros (el estado de
  fallo es final: un error de lectura al encender dejaba el equipo trabado).
- numeros_usados.json ya no se carga como programa (degradaba la etapa con
  ARR_CICLO_CORRUPTO en cada encendido; log del equipo del 7-nov).
- La fila y el detalle del fallo muestran el código ARR_*.
"""

import json

import pytest

from autoclave.backend.arranque import secuencia
from autoclave.backend.arranque.registro import EstadoEtapa, RegistroArranque
from autoclave.backend.arranque.secuencia import ErrorArranque, _correr_etapa

CLAVE = "cargando_configuracion"
REINTENTABLES = frozenset({secuencia.ARR_CONFIG_ILEGIBLE, secuencia.ARR_ERROR_INTERNO})


def _funcion(fallos):
    llamadas = []

    def f():
        llamadas.append(1)
        if fallos:
            raise fallos.pop(0)
        return None
    return f, llamadas


def test_un_fallo_pasajero_se_reintenta_y_la_etapa_termina():
    r = RegistroArranque()
    f, llamadas = _funcion([ErrorArranque(secuencia.ARR_CONFIG_ILEGIBLE, "bloqueado")])
    pausas = []
    assert _correr_etapa(r, CLAVE, f, intentos=3, reintentables=REINTENTABLES,
                         pausa_s=1.0, dormir=pausas.append) is True
    assert len(llamadas) == 2 and pausas == [1.0]
    assert r.estado_de(CLAVE) == EstadoEtapa.OK


def test_error_no_previsto_tambien_se_reintenta():
    r = RegistroArranque()
    f, llamadas = _funcion([RuntimeError("yaml truncado")])
    assert _correr_etapa(r, CLAVE, f, intentos=3, reintentables=REINTENTABLES,
                         dormir=lambda s: None) is True
    assert len(llamadas) == 2


def test_agotados_los_intentos_queda_en_fallo_con_su_codigo():
    r = RegistroArranque()
    f, llamadas = _funcion([ErrorArranque(secuencia.ARR_CONFIG_ILEGIBLE)] * 3)
    assert _correr_etapa(r, CLAVE, f, intentos=3, reintentables=REINTENTABLES,
                         dormir=lambda s: None) is False
    assert len(llamadas) == 3
    assert r.estado_de(CLAVE) == EstadoEtapa.FALLO
    etapa = next(e for e in r.instantanea()["etapas"] if e["clave"] == CLAVE)
    assert etapa["codigo"] == secuencia.ARR_CONFIG_ILEGIBLE


def test_configuracion_invalida_no_se_reintenta():
    r = RegistroArranque()
    f, llamadas = _funcion([ErrorArranque(secuencia.CONFIGURACION_INVALIDA)])
    assert _correr_etapa(r, CLAVE, f, intentos=3, reintentables=REINTENTABLES,
                         dormir=lambda s: None) is False
    assert len(llamadas) == 1


def test_sin_reintentos_por_defecto_como_antes():
    r = RegistroArranque()
    f, llamadas = _funcion([ErrorArranque(secuencia.ARR_CONFIG_ILEGIBLE)])
    assert _correr_etapa(r, CLAVE, f) is False
    assert len(llamadas) == 1


def test_numeros_usados_no_es_un_programa(tmp_path):
    from autoclave.core.managers import cycle_manager as cm
    from autoclave.core.managers.gestion_programas import NUMEROS_USADOS
    assert NUMEROS_USADOS in cm.ARCHIVOS_NO_PROGRAMA
    carpeta = tmp_path / "user"
    carpeta.mkdir()
    (carpeta / NUMEROS_USADOS).write_text(json.dumps([11, 12]), encoding="utf-8")
    m = cm.CycleManager.__new__(cm.CycleManager)
    m.cycles, m.fabrica, m.errores_carga = {}, {}, []
    m.raiz = str(tmp_path)
    m._load_from_folder(str(carpeta), "user")
    assert m.errores_carga == []


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_detalle_del_fallo_muestra_el_codigo(idioma):
    from autoclave.ui_qml.domain import detalle_aviso
    desc, accion = detalle_aviso._textos_arranque(
        {"codigo": "ARR_CONFIG_ILEGIBLE", "sinProgreso": False}, idioma)
    assert "[ARR_CONFIG_ILEGIBLE]" in desc
    assert "ARR_CONFIG_ILEGIBLE" in accion


def test_detalle_sin_codigo_como_antes():
    from autoclave.ui_qml.domain import detalle_aviso
    desc, _ = detalle_aviso._textos_arranque({"codigo": "", "sinProgreso": False}, "es")
    assert "[" not in desc


# ── 27-nov (equipo SN260002): ARR_CICLO_DEFECTO en cada arranque ──────────

def test_sin_bowie_dick_arranca_con_otro_programa_sin_degradar(monkeypatch):
    from types import SimpleNamespace
    from autoclave.backend import context as ctx_mod
    from tests.test_secuencia_arranque import _Ciclos, _configuracion

    class _SinDefecto(_Ciclos):
        def __init__(self):
            super().__init__(con_defecto=False)
            self.alterno = SimpleNamespace(id="instrumental_134")
            self.selected_cycle = None

        def primer_programa_disponible(self, cap=None):
            return self.alterno

    ciclos = _SinDefecto()
    ctx = _configuracion(monkeypatch, ciclos=ciclos)
    monkeypatch.setattr(ctx, "cargar_asignacion_io", lambda: None, raising=False)
    # 2-dic: un equipo sin Bowie & Dick es una configuración normal
    assert ctx.cargar_configuracion() is None
    assert ciclos.selected_cycle.id == "instrumental_134"


def test_bowie_dick_deshabilitado_no_se_preselecciona(monkeypatch):
    from types import SimpleNamespace
    from tests.test_secuencia_arranque import _Ciclos, _configuracion

    class _Deshabilitado(_Ciclos):
        def __init__(self):
            super().__init__(con_defecto=False)
            self.cycles = {"bowe_dick": SimpleNamespace(id="bowe_dick", habilitado=False)}
            self.alterno = SimpleNamespace(id="instrumental_134")
            self.selected_cycle = None

        def primer_programa_disponible(self, cap=None):
            return self.alterno

    ciclos = _Deshabilitado()
    ctx = _configuracion(monkeypatch, ciclos=ciclos)
    monkeypatch.setattr(ctx, "cargar_asignacion_io", lambda: None, raising=False)
    assert ctx.cargar_configuracion() is None
    assert ciclos.selected_cycle.id == "instrumental_134"


def test_sin_ningun_programa_es_bloqueante(monkeypatch):
    from tests.test_secuencia_arranque import _Ciclos, _configuracion
    from autoclave.backend.arranque.secuencia import ErrorArranque

    class _Vacio(_Ciclos):
        def __init__(self):
            super().__init__(con_defecto=False)
            self.cycles = {}

        def primer_programa_disponible(self, cap=None):
            return None

    ctx = _configuracion(monkeypatch, ciclos=_Vacio())
    monkeypatch.setattr(ctx, "cargar_asignacion_io", lambda: None, raising=False)
    with pytest.raises(ErrorArranque) as e:
        ctx.cargar_configuracion()
    assert e.value.codigo == secuencia.ARR_CICLO_DEFECTO


def test_primer_programa_disponible_salta_deshabilitados_y_danados():
    from types import SimpleNamespace as N
    from autoclave.core.managers.cycle_manager import CycleManager
    m = CycleManager.__new__(CycleManager)
    m.cycles = {
        "a": N(id="a", number=1, habilitado=False, danado=[]),
        "b": N(id="b", number=2, habilitado=True, danado=["x"]),
        "c": N(id="c", number=5, habilitado=True, danado=[]),
        "d": N(id="d", number=3, habilitado=True, danado=[]),
        "e": N(id="e", number=None, habilitado=True, danado=[]),
    }
    assert m.primer_programa_disponible().id == "d"
    m.cycles = {}
    assert m.primer_programa_disponible() is None


def test_programa_ilegible_queda_en_el_log(tmp_path, caplog):
    import logging
    from autoclave.core.managers import cycle_manager as cm
    carpeta = tmp_path / "user"
    carpeta.mkdir()
    (carpeta / "bowe_dick.json").write_text("{ roto", encoding="utf-8")
    m = cm.CycleManager.__new__(cm.CycleManager)
    m.cycles, m.fabrica, m.errores_carga = {}, {}, []
    m.raiz = str(tmp_path)
    with caplog.at_level(logging.ERROR, logger="autoclave.core.managers.cycle_manager"):
        m._load_from_folder(str(carpeta), "user")
    assert "bowe_dick.json" in caplog.text and "JSONDecodeError" in caplog.text
