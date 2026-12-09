# autoclave/backend/rutas/historial.py
#
# Historial de ciclos (/cycle/summary, /cycle/list, /cycle/history).
# ORG-12 (tanda 15): movido sin cambios desde backend/server.py; se registra
# en server.py con app.include_router.

import logging
from datetime import date, timedelta
from typing import Annotated, Literal
from fastapi import HTTPException, Query
from pydantic import BaseModel, Field
from autoclave.core.runtime import progreso_ciclo
from autoclave.core.runtime import sensores_ciclo as sc
from autoclave.services.domain.logging.ticket_formatter import format_ticket, para_impresora
from fastapi import APIRouter

from autoclave.utils import periodos
from autoclave.backend.dependencias import context
from autoclave.backend.rutas._comun import (_ciclo_json, _encolar_en_impresora,
    _inicio_del_dia, _no_conforme_json, _rango_del_periodo)

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/cycle/summary")
def get_cycle_summary():
    """Resumen de solo lectura para el Resumen del Sistema del Menú Principal
    (planeacion_menu_principal_ui_qml.md, D-14)."""
    r = context.db.get_resumen_ciclos(_inicio_del_dia())
    ultimo = _ciclo_json(r["ultimo"]) if r["ultimo"] is not None else None
    return {
        "ciclos_totales": r["total"],   # TODO(MP-06a): último numero_ciclo, no contador persistente
        "ciclos_hoy":     r["hoy"],
        "ultimo_ciclo":   ultimo,
    }


@router.get("/cycle/list")
def get_cycle_list(periodo: Literal["dia", "semana", "mes", "anio"] = "dia",
                   fecha: Annotated[date | None, Query(ge=periodos.FECHA_MINIMA,
                                                       le=periodos.FECHA_MAXIMA)] = None,
                   terminados: bool = False, limite: int = 500):
    """Ciclos del periodo de calendario que contiene `fecha` (por defecto hoy), más
    recientes primero; solo lectura. Lo usan la ventana de Ciclos hoy (periodo=dia,
    terminados=true: los mismos que cuenta /cycle/summary) y la de Historial (por
    fecha de inicio, con los interrumpidos). truncado = había más de `limite`;
    desde/hasta = primer y último día del periodo, para rotularlo."""
    limite = max(1, min(limite, 2000))
    if fecha is None:
        fecha = date.fromisoformat(_inicio_del_dia()[:10])
    desde, hasta = _rango_del_periodo(periodo, fecha)
    filas = context.db.get_ciclos_desde(desde, terminados, limite + 1, hasta=hasta)
    return {
        "periodo":   periodo,
        "desde":     desde[:10],
        "hasta":     (date.fromisoformat(hasta[:10]) - timedelta(days=1)).isoformat(),
        "ciclos":    [_ciclo_json(f) for f in filas[:limite]],
        "truncado":  len(filas) > limite,
    }


class _ImprimirCiclosBody(BaseModel):
    ids: list[int] = Field(min_length=1)


@router.post("/cycle/history/print")
def print_cycle_history(body: _ImprimirCiclosBody):
    """Reimprime en la impresora térmica el ticket de cada ciclo pedido, en ese
    orden (404 y nada impreso si alguno no existe; 409/503: _encolar_en_impresora)."""
    tickets = []
    for ciclo_id in body.ids:
        ciclo = context.db.get_ciclo(ciclo_id)
        if ciclo is None:
            raise HTTPException(status_code=404, detail=f"Ciclo {ciclo_id} no encontrado")
        lecturas = [dict(r) for r in context.db.get_lecturas_para_imprimir(ciclo_id)]
        # TIR-02/08: la interlínea de la tabla solo en lo que va a la impresora
        tickets.append(para_impresora(format_ticket(
            _con_alarmas(_con_carga(dict(ciclo), ciclo_id), ciclo_id), lecturas)))
    _encolar_en_impresora(tickets)
    return {"ok": True, "impresos": len(tickets)}


@router.get("/cycle/history/{ciclo_id}/graph")
def get_cycle_history_graph(ciclo_id: int):
    """Serie de la gráfica (lecturas_grafica, ~1 s, t_s monotónico) de un ciclo
    del historial, con el mismo formato que /cycle/current/graph. Solo lectura;
    la usa la ventana flotante de Último ciclo del Menú Principal (D-21)."""
    if context.db.get_ciclo(ciclo_id) is None:
        raise HTTPException(status_code=404, detail="Ciclo no encontrado")
    rows = context.db.get_lecturas_grafica(ciclo_id)
    # Tanda 17 (SON-01): las sondas instaladas, también las No en uso (monitoreo)
    sondas = sc.sondas_grafica(getattr(context, "profile", None))
    return {
        "ciclo_db_id": ciclo_id,
        "lecturas": [
            {
                "id":          r["id"],
                "t_s":         r["t_s"],
                "fase":        r["fase"],
                "fase_ui":     progreso_ciclo.fase_ui(r["fase"]),
                **sc.temperaturas_grafica(r, sondas),
                "pres_camara": r["pres_camara"],
            }
            for r in rows
        ],
    }


@router.get("/cycle/history")
def get_cycle_history(limite: int = 50, carga: str | None = None):
    """Lista de ciclos registrados (más recientes primero).
    RCB-07.3: con `carga`, búsqueda inversa por lote o código de elemento
    (coincidencia exacta, sin distinguir mayúsculas): responde
    {"carga", "ciclos": [filas como /cycle/list], "truncado"} con hasta 500
    ciclos; un texto que no cumple las reglas de lectura da 422. Sin `carga`
    la respuesta no cambia."""
    if carga is not None:
        return _buscar_por_carga(carga)
    rows = context.db.get_ciclos_recientes(limite)
    return [
        {
            "id":            r["id"],
            "numero_ciclo":  r["numero_ciclo"],
            "fecha_inicio":  r["fecha_inicio"],
            "fecha_fin":     r["fecha_fin"],
            "nombre_ciclo":  r["nombre_ciclo"],
            "resultado":     r["resultado"],
            **_no_conforme_json(r),   # P4 (tanda 16, D-14.4)
        }
        for r in rows
    ]


_LIMITE_BUSQUEDA_CARGA = 500


def _buscar_por_carga(texto: str) -> dict:
    from autoclave.backend.dependencias import RechazoApi
    from autoclave.core.runtime import registro_carga as rc
    buscado, motivo = rc.validar_codigo(texto)
    if motivo:
        raise RechazoApi(422, "carga_invalida", "Texto de búsqueda no válido",
                         extra={"motivo": motivo})
    filas = context.db.buscar_ciclos_por_carga(buscado, _LIMITE_BUSQUEDA_CARGA + 1)
    return {"carga": buscado,
            "ciclos": [{**_ciclo_json(f), "lote": f["lote_carga"]}
                       for f in filas[:_LIMITE_BUSQUEDA_CARGA]],
            "truncado": len(filas) > _LIMITE_BUSQUEDA_CARGA}


def _con_carga(ciclo: dict, ciclo_id: int) -> dict:
    """RCB-06.4/07: agrega la carga guardada del ciclo (`carga`: lote, modo de
    impresión al iniciar y elementos) si la tiene; sin carga el ciclo sale
    igual que antes. Las columnas lote_carga e impresion_carga se quitan si son
    nulas por la misma razón."""
    ciclo = {k: v for k, v in ciclo.items()
             if not (k in ("lote_carga", "impresion_carga") and v is None)}
    try:
        carga = context.db.get_carga_ciclo(ciclo_id)
    except Exception:
        logger.exception("No se pudo leer la carga del ciclo %s", ciclo_id)
        carga = None
    if isinstance(carga, dict):
        ciclo["carga"] = carga
    return ciclo


def _con_alarmas(ciclo: dict, ciclo_id: int) -> dict:
    """RAC-02 (8-dic): agrega `alarmas`, las filas de alarmas_historial del
    ciclo en orden cronológico (FC-03), para el ticket reimpreso, el PDF y el
    correo. Sin alarmas o ante un error, el ciclo sale sin la clave (el
    ticket queda como antes)."""
    try:
        alarmas = context.db.get_alarmas_de_ciclo(ciclo_id)
    except Exception:
        logger.exception("No se pudieron leer las alarmas del ciclo %s", ciclo_id)
        alarmas = []
    if alarmas:
        ciclo["alarmas"] = [dict(a) for a in alarmas]
    return ciclo


def _sin_originales_nulos(ciclo: dict) -> dict:
    """Un ciclo de fabricación sale igual que antes: sin las columnas de originales vacías."""
    return {k: v for k, v in ciclo.items()
            if not (k in ("serie_original", "modelo_original") and v is None)}


@router.get("/cycle/history/{ciclo_id}/ticket")
def get_cycle_ticket(ciclo_id: int):
    """Lecturas marcadas para_imprimir (formato ticket)."""
    ciclo = context.db.get_ciclo(ciclo_id)
    if ciclo is None:
        raise HTTPException(status_code=404, detail="Ciclo no encontrado")

    rows = context.db.get_lecturas_para_imprimir(ciclo_id)
    respuesta = {
        # P4 (D-14.4), RCB-07, RAC-02 (alarmas del ciclo)
        "ciclo":    _con_alarmas(_con_carga({**_sin_originales_nulos(dict(ciclo)),
                                             **_no_conforme_json(ciclo)}, ciclo_id), ciclo_id),
        "lecturas": [dict(r) for r in rows],
    }
    # RAC-01: número actual del programa, como en el listado (_ciclo_json),
    # para la vista del ciclo del PDF del correo
    try:
        programa = context.cycle_manager.cycles.get(ciclo["tipo_ciclo"])
        respuesta["ciclo"]["programa_numero"] = getattr(programa, "number", None)
    except Exception:
        respuesta["ciclo"]["programa_numero"] = None
    return respuesta
