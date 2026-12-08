# ui_qml/domain/informes_correo.py
#
# RAC-03/RAC-04 (8-dic, pedidos de Cristian Cubides): textos de los PDF que se
# envían por correo desde Opciones › Bitácora (la bitácora con los filtros de
# la pantalla) y desde Reportes (informe de fallos del equipo del periodo).
# Puro, sin Qt ni red: recibe lo que ya devolvió el backend y el traductor
# `t(clave, **kw)` (i18n.t con el idioma vigente) y arma el documento que
# dibuja exportacion/pdf_listado.py. Solo los roles ingeniero y admin pueden
# enviarlos (ROLES_INFORMES; el control vive en la UI, como DR-H08).

from collections import OrderedDict

from autoclave.auth.roles import ROL_ADMIN, ROL_INGENIERO
from autoclave.services.domain.logging.ticket_formatter import (alarmas_validas, hora_alarma,
                                                                titulo_alarma)
from autoclave.state_machine.alarms.catalogo import codigo_visible
from autoclave.ui_qml.domain import resumen_sistema as dominio

# RAC-03: roles que pueden enviar la bitácora y el informe de fallos
ROLES_INFORMES = frozenset({ROL_ADMIN, ROL_INGENIERO})
# tope de filas de la bitácora en un envío (por_pagina 100 × 50 páginas);
# DECISIÓN SIN CONFIRMAR
MAX_FILAS_BITACORA = 5000
# tope de alarmas del informe de fallos (el de GET /alarms/history)
MAX_ALARMAS_INFORME = 1000

_PROP_BITACORA = (0.0, 0.11, 0.19, 0.33)
_PROP_RESUMEN = (0.0, 0.25, 0.62, 0.72, 0.84)
_PROP_ALARMAS = (0.0, 0.16, 0.42, 0.74, 0.84)
_PROP_CICLOS = (0.0, 0.10, 0.27, 0.57)


def rol_permite_informes(rol) -> bool:
    """True solo para ingeniero o admin (falla cerrada ante cualquier otro valor)."""
    return isinstance(rol, str) and rol in ROLES_INFORMES


def _fecha(ts) -> str:
    return dominio.formatear_fecha(ts)


def frase_bitacora(fila: dict, t) -> str:
    """La misma frase que arma OpcionesBitacora.qml (clave del catálogo con
    entidad, anterior, nuevo y evento)."""
    return t(str(fila.get("clave_texto") or "bitacora.ev_generico"),
             entidad=str(fila.get("entidad") or ""), anterior=str(fila.get("anterior") or ""),
             nuevo=str(fila.get("nuevo") or ""), evento=str(fila.get("evento") or ""))


def documento_bitacora(filas, filtros: dict, empresa: str, truncado: bool, t) -> dict:
    """PDF de la bitácora: filas de GET /audit_log (presentadas por
    core/runtime/bitacora.presentar) en el orden recibido. `filtros`:
    {"desde", "hasta", "usuario", "categoria"} con los textos ya legibles."""
    filas = [f for f in (filas or []) if isinstance(f, dict)]
    todos = t("bitacora.todos")
    lineas = [
        t("informes_correo.filtro_periodo", desde=filtros.get("desde") or todos,
          hasta=filtros.get("hasta") or todos),
        t("informes_correo.filtro_usuario", usuario=filtros.get("usuario") or todos),
        t("informes_correo.filtro_tipo", tipo=filtros.get("categoria") or todos),
        t("informes_correo.total_filas", n=len(filas)),
    ]
    if truncado:
        lineas.append(t("informes_correo.bitacora_truncada", n=len(filas)))
    return {
        "empresa": empresa,
        "titulo": t("informes_correo.bitacora_titulo"),
        "lineas": lineas,
        "secciones": [{
            "titulo": t("informes_correo.bitacora_seccion"),
            "columnas": [t("informes_correo.col_fecha"), t("informes_correo.col_hora"),
                         t("informes_correo.col_usuario"), t("informes_correo.col_evento")],
            "proporciones": _PROP_BITACORA,
            "filas": [[_fecha(f.get("ts")), str(f.get("ts") or "")[11:19],
                       str(f.get("usuario") or "") or "sistema", frase_bitacora(f, t)]
                      for f in filas],
            "vacio": t("bitacora.vacia"),
        }],
    }


def resumen_por_codigo(alarmas, idioma: str) -> list[list[str]]:
    """Una fila por código (código visible, título, nivel, cantidad y última
    aparición), de más a menos frecuente; a igual cantidad, la más reciente."""
    grupos: "OrderedDict[str, dict]" = OrderedDict()
    for a in alarmas_validas(alarmas):
        codigo = str(a.get("codigo"))
        g = grupos.setdefault(codigo, {"n": 0, "ultima": "", "fila": a})
        g["n"] += 1
        ap = str(a.get("aparecida") or "")
        if ap > g["ultima"]:
            g["ultima"], g["fila"] = ap, a
    # dos ordenamientos estables: primero la más reciente, luego la cantidad
    orden = sorted(grupos.items(), key=lambda kv: kv[1]["ultima"], reverse=True)
    orden.sort(key=lambda kv: -kv[1]["n"])
    return [[codigo_visible(c), titulo_alarma(g["fila"], idioma), str(g["fila"].get("nivel") or ""),
             str(g["n"]), f"{_fecha(g['ultima'])} {hora_alarma(g['ultima'])}"]
            for c, g in orden]


def ciclo_no_exitoso(ciclo: dict) -> bool:
    """Todo resultado distinto de COMPLETADO (también desconocido); un ciclo
    aún en curso (sin resultado ni fecha de fin) no cuenta."""
    ciclo = ciclo or {}
    resultado = str(ciclo.get("resultado") or "")
    if not resultado and not ciclo.get("fecha_fin"):
        return False
    return resultado != "COMPLETADO"


def documento_fallos(alarmas, ciclos, rotulo_periodo: str, empresa: str, truncado: bool,
                     idioma: str, t) -> dict:
    """Informe de fallos del equipo del periodo: resumen por código, lista
    cronológica de alarmas y fallos (GET /alarms/history, la más reciente
    primero) y ciclos que no terminaron COMPLETADO (GET /cycle/list)."""
    alarmas = alarmas_validas(alarmas)
    no_exitosos = [c for c in (ciclos or []) if isinstance(c, dict) and ciclo_no_exitoso(c)]
    sin_resolver = t("exportacion.alarmas_sin_resolver")
    lineas = [t("informes_correo.periodo", periodo=rotulo_periodo),
              t("informes_correo.total_alarmas", n=len(alarmas)),
              t("informes_correo.total_ciclos_fallidos", n=len(no_exitosos))]
    if truncado:
        lineas.append(t("informes_correo.alarmas_truncadas", n=len(alarmas)))
    filas_ciclos = []
    for c in no_exitosos:
        fila = dominio.ciclo_presentable(c)
        clave = fila["resultado"]
        resultado = t("menu.resultado_" + clave.lower()) if clave else dominio.SIN_DATO
        if fila["resultado_detalle"]:
            resultado += f" ({fila['resultado_detalle']})"
        filas_ciclos.append([fila["numero"], f"{fila['fecha']} {fila['hora']}",
                             f"{fila['programa']} · {fila['programa_nombre']}", resultado])
    return {
        "empresa": empresa,
        "titulo": t("informes_correo.fallos_titulo"),
        "lineas": lineas,
        "secciones": [
            {"titulo": t("informes_correo.seccion_resumen"),
             "columnas": [t("exportacion.alarmas_col_codigo"), t("exportacion.alarmas_col_alarma"),
                          t("informes_correo.col_nivel"), t("informes_correo.col_cantidad"),
                          t("informes_correo.col_ultima")],
             "proporciones": _PROP_RESUMEN, "mono": (0,),
             "filas": resumen_por_codigo(alarmas, idioma),
             "vacio": t("informes_correo.sin_alarmas")},
            {"titulo": t("informes_correo.seccion_alarmas"),
             "columnas": [t("exportacion.alarmas_col_aparicion"),
                          t("exportacion.alarmas_col_codigo"), t("exportacion.alarmas_col_alarma"),
                          t("informes_correo.col_nivel"), t("exportacion.alarmas_col_resuelta")],
             "proporciones": _PROP_ALARMAS, "mono": (1,),
             "filas": [[f"{_fecha(a.get('aparecida'))} {hora_alarma(a.get('aparecida'))}",
                        codigo_visible(str(a.get("codigo"))), titulo_alarma(a, idioma),
                        str(a.get("nivel") or ""),
                        (f"{_fecha(a.get('resuelta'))} {hora_alarma(a.get('resuelta'))}"
                         if a.get("resuelta") else sin_resolver)]
                       for a in alarmas],
             "vacio": t("informes_correo.sin_alarmas")},
            {"titulo": t("informes_correo.seccion_ciclos"),
             "columnas": [t("informes_correo.col_ciclo"), t("informes_correo.col_inicio"),
                          t("informes_correo.col_programa"), t("informes_correo.col_resultado")],
             "proporciones": _PROP_CICLOS, "filas": filas_ciclos,
             "vacio": t("informes_correo.sin_ciclos_fallidos")},
        ],
    }
