# ui_qml/domain/ciclo_en_curso.py
#
# Datos de la pantalla de ciclo en curso (Pantallas/PantallaCicloEnCurso.qml)
# a partir de las respuestas del backend:
#   GET /cycle/current/progress -> fases que aplican, estado y duración por fase,
#                                  transcurrido y restante (s, reloj monotónico)
#   GET /cycle/current/graph    -> serie de la gráfica (histórico + incremental)
#
# La UI no calcula tiempos ni traduce fases: solo valida (frontera de confianza,
# §6.1 principio 3 de planeacion_ui_dual_pantalla.md) y reorganiza para QML.
# Un dato mal formado se descarta o queda sin lectura (None), nunca tumba el resto.

import math

from autoclave import i18n
from autoclave.core.runtime.progreso_ciclo import FASES_UI, TOPE_FRACCION_ACTIVA
from autoclave.ui_qml.domain import entrega_camara, fin_de_ciclo

# FC-06 (tanda 21): fallida (fallo, emergencia) e interrumpida (cancelación)
_ESTADOS_FASE = {"completada", "activa", "pendiente", "fallida", "interrumpida"}
_RESULTADOS = {"exitoso", "cancelado", "fallo"}
# Tanda 17 (SON-01): también temp_2_camara (sonda de Cámara 2, en uso o de monitoreo)
_SERIES = ("temp_camara", "temp_ref", "pres_camara", "temp_2_camara")


# LLF: nivel solo visual de una fase activa sin fracción (indeterminada)
NIVEL_INDETERMINADO = 0.25


def _fraccion(estado: str, valor) -> float | None:
    """Fracción de llenado de una fase según su estado (contrato LLF A-2)."""
    if estado == "completada":
        return 1.0
    if estado in ("fallida", "interrumpida"):
        return None
    if estado != "activa":
        return 0.0
    v = _numero(valor)
    if v is None or v < 0 or v > 1:
        return None
    return min(v, TOPE_FRACCION_ACTIVA)


def _referencia(valor) -> float | None:
    v = _numero(valor)
    return v if v is not None and v >= 0 else None


def _numero(valor) -> float | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return float(valor) if math.isfinite(valor) else None


class AcumuladorGrafica:
    """Serie de la gráfica del ciclo en curso, acumulada de forma incremental.

    desde_id: último id recibido (None = pedir el histórico completo).
    Si el backend responde con otro ciclo, se descarta lo acumulado.
    """

    def __init__(self):
        self.ciclo_db_id: int | None = None
        self._reiniciar()

    def _reiniciar(self):
        self.desde_id: int | None = None
        self._t_min: list[float] = []
        self._fase_ui: list[str | None] = []
        self._series: dict[str, list] = {s: [] for s in _SERIES}

    def incorporar(self, respuesta) -> bool:
        """Agrega las lecturas nuevas; True si cambió algo."""
        if not isinstance(respuesta, dict):
            return False
        lecturas = respuesta.get("lecturas")
        if not isinstance(lecturas, list):
            return False

        cambio = False
        ciclo = respuesta.get("ciclo_db_id")
        if ciclo != self.ciclo_db_id:
            cambio = bool(self._t_min) or self.ciclo_db_id is not None
            self.ciclo_db_id = ciclo
            self._reiniciar()

        for lectura in lecturas:
            if not isinstance(lectura, dict):
                continue
            ident, t_s = lectura.get("id"), _numero(lectura.get("t_s"))
            if isinstance(ident, bool) or not isinstance(ident, int) or t_s is None:
                continue
            if self.desde_id is not None and ident <= self.desde_id:
                continue
            self.desde_id = ident
            self._t_min.append(t_s / 60.0)
            fase = lectura.get("fase_ui")
            self._fase_ui.append(fase if fase in FASES_UI else None)
            for s in _SERIES:
                self._series[s].append(_numero(lectura.get(s)))
            cambio = True
        return cambio

    def datos(self) -> dict:
        return {"t_min": list(self._t_min), **{s: list(v) for s, v in self._series.items()}}

    def inicios_de_fase(self, aplicables) -> list[dict]:
        """Inicio (min) de cada fase que aplica, en orden de aparición. La
        primera dibujada arranca en 0 (una fase saltada deja un instante suelto)."""
        inicios: list[dict] = []
        vistas: set[str] = set()
        for t, fase in zip(self._t_min, self._fase_ui):
            if fase is None or fase in vistas or fase not in aplicables:
                continue
            vistas.add(fase)
            inicios.append({"clave": fase, "inicioMin": 0.0 if not inicios else t})
        return inicios


def normalizar_progreso(respuesta) -> dict:
    """Respuesta de GET /cycle/current/progress validada para la pantalla."""
    vacio = {"activo": False, "ciclo_db_id": None, "fase_ciclo": "", "fase_activa": None,
             "resultado": None, "fase_terminacion": None, "terminacion": None, "alarmas_ciclo": [],
             "fases": [], "aplicables": [], "transcurrido_s": None, "restante_s": None,
             "detalle_fase": None, "entrega": entrega_camara.normalizar_entrega(None, None),
             "f0": None}
    if not isinstance(respuesta, dict) or respuesta.get("activo") is not True:
        return vacio

    fases = []
    for f in respuesta.get("fases") if isinstance(respuesta.get("fases"), list) else []:
        if not isinstance(f, dict) or f.get("fase") not in FASES_UI:
            continue
        estado = f.get("estado")
        estado = estado if estado in _ESTADOS_FASE else "pendiente"
        fases.append({
            "fase": f["fase"],
            "estado": estado,
            "duracion_s": _numero(f.get("duracion_s")),
            "fraccion": _fraccion(estado, f.get("fraccion")),
            "referencia_s": _referencia(f.get("referencia_s")),
        })

    # Un resultado desconocido se descarta (None) como antes: tratarlo como
    # terminado con el ciclo en marcha quitaría CANCELAR. La falla cerrada de
    # FC-01 rige dentro del panel (terminación desconocida -> fallo).
    resultado = respuesta.get("resultado") if respuesta.get("resultado") in _RESULTADOS else None
    fase_term = respuesta.get("fase_terminacion")
    fase_activa = respuesta.get("fase_activa")
    fase_ciclo = respuesta.get("fase_ciclo")
    ciclo = respuesta.get("ciclo_db_id")
    return {
        "activo": True,
        "ciclo_db_id": ciclo if isinstance(ciclo, int) and not isinstance(ciclo, bool) else None,
        "fase_ciclo": fase_ciclo if isinstance(fase_ciclo, str) else "",
        "fase_activa": fase_activa if fase_activa in FASES_UI else None,
        "resultado": resultado,
        # FC-06/FC-13 (tanda 21): fase y datos de la terminación; mal formados,
        # listas vacías y tipo "fallo" (fin_de_ciclo.normalizar_terminacion)
        "fase_terminacion": fase_term if resultado is not None and fase_term in FASES_UI else None,
        "terminacion": fin_de_ciclo.normalizar_terminacion(respuesta.get("terminacion"), resultado),
        "alarmas_ciclo": (fin_de_ciclo.normalizar_alarmas(respuesta.get("alarmas_ciclo"))
                          if resultado is not None else []),
        "fases": fases,
        "aplicables": [f["fase"] for f in fases],
        "transcurrido_s": _numero(respuesta.get("transcurrido_s")),
        "restante_s": _numero(respuesta.get("restante_s")),
        "detalle_fase": normalizar_detalle(respuesta.get("detalle_fase")),
        # F0E-05 (12-dic): F0 en vivo de todo el ciclo (None fuera de laboratorio)
        "f0": normalizar_f0(respuesta.get("f0")),
        # ENT-09 (tanda 31): entrega de la cámara; sin ella, no entregada
        "entrega": entrega_camara.normalizar_entrega(respuesta.get("entrega"), resultado),
    }


# ── T30-02 (tanda 30): texto de progreso de la fase activa ───────────────
_TIPOS_DETALLE = {
    "presion": ("actual", "objetivo"),
    "temperatura": ("actual", "objetivo"),
    "estabilizando": ("transcurrido_s", "total_s"),
    "exposicion": ("transcurrido_s", "total_s", "f0", "f0_objetivo"),
    "tiempo": ("transcurrido_s", "total_s"),
    "prevacio": ("pulso", "total"),
}


def normalizar_detalle(valor) -> dict | None:
    """`detalle_fase` validado: solo tipos conocidos y números finitos; un campo
    mal formado queda None (se mostrará «—»), nunca tumba el resto."""
    if not isinstance(valor, dict) or valor.get("tipo") not in _TIPOS_DETALLE:
        return None
    salida = {"tipo": valor["tipo"]}
    for campo in _TIPOS_DETALLE[valor["tipo"]]:
        salida[campo] = _numero(valor.get(campo))
    if valor["tipo"] == "prevacio":
        salida["nivel"] = valor.get("nivel") if valor.get("nivel") in ("bajo", "alto") else None
    return salida


_CRITERIOS_F0 = ("tiempo", "tiempo_y_f0", "solo_f0")


def normalizar_f0(valor) -> dict | None:
    """F0E-05: `f0` del progreso validado (total, exposicion, objetivo,
    criterio); None si no es un dict o el total no es un número finito."""
    if not isinstance(valor, dict):
        return None
    total = _numero(valor.get("total"))
    if total is None:
        return None
    criterio = valor.get("criterio") if valor.get("criterio") in _CRITERIOS_F0 else None
    return {"total": total, "exposicion": _numero(valor.get("exposicion")),
            "objetivo": _numero(valor.get("objetivo")) if criterio not in (None, "tiempo") else None,
            "criterio": criterio}


def texto_f0(f0, idioma: str) -> str:
    """F0E-05: valor del indicador F0 de Ciclo en curso: el F0 total y, con F0
    como criterio, «exposición / objetivo» en su lugar; "" sin F0 (el
    indicador se oculta)."""
    try:
        d = normalizar_f0(f0)      # idempotente: también acepta el ya normalizado
        if d is None:
            return ""
        from autoclave.ui_qml.domain.formato_numerico import formatear_decimal
        if d["objetivo"] is not None and d["exposicion"] is not None:
            return i18n.t("progreso_fase.f0_vivo_objetivo", idioma,
                          actual=formatear_decimal(d["exposicion"], 1),
                          objetivo=formatear_decimal(d["objetivo"], 1))
        return i18n.t("progreso_fase.f0_vivo", idioma, actual=formatear_decimal(d["total"], 1))
    except Exception:
        return ""


def _mmss(segundos) -> str | None:
    v = _numero(segundos)
    if v is None or v < 0:
        return None
    s = int(v)
    return f"{s // 60}:{s % 60:02d}"


def texto_progreso(detalle, idioma: str) -> str:
    """Texto de progreso de la fase activa en las unidades vigentes del equipo
    (`unidades_qml`) e `idioma`; «—» sin dato. Dato crudo en °C / kPa abs."""
    sin = i18n.t("sistema.sin_lectura", idioma)
    try:
        d = normalizar_detalle(detalle)
        if d is None:
            return sin
        tipo = d["tipo"]
        if tipo in ("presion", "temperatura"):
            from autoclave.ui_qml.domain import pantalla_ciclo as pc
            if d["actual"] is None or d["objetivo"] is None:
                return sin
            if tipo == "presion":
                a, o = pc.formatear_presion(d["actual"]), pc.formatear_presion(d["objetivo"])
                unidad = pc.simbolo_presion(d["actual"])
            else:
                a, o = pc.formatear_temperatura(d["actual"]), pc.formatear_temperatura(d["objetivo"])
                unidad = pc.simbolo_temperatura()
            if pc.SIN_DATO in (a, o):
                return sin
            return i18n.t("progreso_fase.valor_objetivo", idioma, actual=a, objetivo=o, unidad=unidad)
        if tipo == "prevacio":
            if d["pulso"] is None or d["total"] is None or d["nivel"] is None:
                return sin
            return i18n.t("progreso_fase.prevacio", idioma, pulso=int(d["pulso"]), total=int(d["total"]),
                          nivel=i18n.t(f"progreso_fase.nivel_{d['nivel']}", idioma))
        a, o = _mmss(d["transcurrido_s"]), _mmss(d["total_s"])
        if (tipo == "exposicion" and (a is None or o is None)
                and d["f0"] is not None and d["f0_objetivo"] is not None):
            # F0E-04: con «solo F0» no hay conteo de tiempo; solo el F0
            from autoclave.ui_qml.domain.formato_numerico import formatear_decimal
            return i18n.t("progreso_fase.f0", idioma, actual=formatear_decimal(d["f0"], 1),
                          objetivo=formatear_decimal(d["f0_objetivo"], 1),
                          unidad=i18n.t("unidades.tiempo", idioma))
        if a is None or o is None:
            return sin
        if tipo == "estabilizando":
            return i18n.t("progreso_fase.estabilizando", idioma, actual=a, total=o)
        texto = i18n.t("progreso_fase.tiempo", idioma, actual=a, total=o,
                       unidad=i18n.t("unidades.tiempo", idioma))
        if tipo == "exposicion" and d["f0"] is not None and d["f0_objetivo"] is not None:
            from autoclave.ui_qml.domain.formato_numerico import formatear_decimal
            texto += "  " + i18n.t("progreso_fase.f0", idioma, actual=formatear_decimal(d["f0"], 1),
                                   objetivo=formatear_decimal(d["f0_objetivo"], 1),
                                   unidad=i18n.t("unidades.tiempo", idioma))
        return texto
    except Exception:
        return sin
