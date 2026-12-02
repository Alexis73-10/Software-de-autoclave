# autoclave/backend/rutas/laboratorio.py
#
# Software de trazabilidad de laboratorio (LAB, 2-dic; informe
# docs/informes/laboratorio_autoclave/R_informe.md). Sin rol, como la lectura
# del catálogo de carga: la ventana «Carga» de Preciclo trabaja sin sesión.
#
# - GET /laboratorio/estado: habilitado, conectado, último contacto, envíos
#   pendientes y rechazados, error de autenticación, prefijos y equipo (nunca
#   el token).
# - POST /laboratorio/verificar {identificador, borrador_id}: validación
#   local y consulta al servidor con tiempo corto; sin conexión responde 200
#   con `resultado = sin_conexion` (la lectura no se rechaza por la red).
#   409 `laboratorio_deshabilitado` si no hay configuración válida.
# Nada aquí toca el control del ciclo ni las salidas. Las funciones son
# síncronas (FastAPI las corre en su grupo de hilos, nunca en el lazo).

import logging

from fastapi import APIRouter
from pydantic import BaseModel, Field

from autoclave.backend.dependencias import RechazoApi, context

logger = logging.getLogger(__name__)

router = APIRouter()

LABORATORIO_DESHABILITADO = "laboratorio_deshabilitado"


class _VerificarLaboratorioBody(BaseModel):
    identificador: str = Field(..., max_length=128)
    borrador_id: str = Field("", max_length=64)


@router.get("/laboratorio/estado")
def get_estado_laboratorio():
    return context.laboratorio.estado_publico()


@router.post("/laboratorio/verificar")
def post_verificar_laboratorio(body: _VerificarLaboratorioBody):
    servicio = context.laboratorio
    if not servicio.habilitado:
        raise RechazoApi(409, LABORATORIO_DESHABILITADO,
                         "Conexión con el laboratorio deshabilitada")
    return servicio.verificar(body.identificador, body.borrador_id)
