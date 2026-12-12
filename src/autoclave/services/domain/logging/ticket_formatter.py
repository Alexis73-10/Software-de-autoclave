# services/domain/logging/ticket_formatter.py
#
# Formato único de ticket de ciclo — compartido entre la impresión en tiempo
# real (CycleLogger, fila por fila mientras el ciclo corre) y la reimpresión
# de ciclos guardados en la DB (ciclos.py, con todos los datos disponibles
# de una vez). Ambos casos arman el mismo texto llamando a format_header(),
# format_row() (una vez por lectura) y format_footer() en orden.
#
# "Temp. final" (temperatura de la última lectura) sólo se conoce al cerrar
# el ciclo, así que vive en el pie — no se puede insertar antes de la tabla
# en un ticket que ya se imprimió en papel.

import json
import re
from dataclasses import dataclass
from datetime import datetime

from autoclave.core.runtime import unidades as u
from autoclave.state_machine.alarms.catalogo import CATALOGO, codigo_visible, texto_con_codigos_visibles


# ── I3 (tanda 5): idioma y unidades vigentes al generar el ticket ─────────
# Los valores guardados siguen en °C y kPa absolutos; el ticket solo los
# presenta. El ticket es cp437: sin "°" (se imprime "C"/"F" como antes).

@dataclass(frozen=True)
class Presentacion:
    idioma: str = "es"
    temperatura: str = "C"
    presion: str = "kPa"
    p_atm: float | None = None


_POR_DEFECTO = Presentacion()
_proveedor = None          # callable -> Presentacion (lo fija el backend al arrancar)


def fijar_proveedor(proveedor) -> None:
    global _proveedor
    _proveedor = proveedor


def presentacion_actual() -> Presentacion:
    """La vigente; ante cualquier error, español en °C y kPa (nunca lanza)."""
    try:
        p = _proveedor() if _proveedor is not None else _POR_DEFECTO
        u.validar(p.temperatura, p.presion)
        return p if p.idioma in ("es", "en") else _POR_DEFECTO
    except Exception:
        return _POR_DEFECTO


# X9 (tanda 9, D9-13.4): los rótulos del ticket viven en el catálogo
# (i18n/<idioma>.json → ticket_ciclo.*). Ticket de ancho fijo: se permiten
# abreviaturas solo aquí (DECISIÓN SIN CONFIRMAR de D9-13.4).
_SECCION = "ticket_ciclo."
_MESES_EN = {1: "JAN", 2: "FEB", 3: "MAR", 4: "APR", 5: "MAY", 6: "JUN",
             7: "JUL", 8: "AUG", 9: "SEP", 10: "OCT", 11: "NOV", 12: "DEC"}
_RESULTADOS = ("COMPLETADO", "CANCELADO", "INTERRUMPIDO", "EMERGENCIA", "FALLO",
               "SENSOR_AUSENTE")


# P4 (tanda 16, D-14.4): marca NO CONFORME de un ciclo. Se reconoce por el
# aviso que CicloState anotaba en estado.avisos_ciclo (C-13.7b) y que
# CycleLogger guarda en la columna avisos_ticket; no hay columna propia ni
# resultado nuevo (el resultado técnico sigue siendo COMPLETADO).
# FC-08 (tanda 21): ya no se escribe; solo lectura de ciclos guardados.
CLAVE_NO_CONFORME = "ticket_ciclo.no_conforme_referencia"


def avisos_no_conforme(avisos) -> bool:
    """True si la lista de avisos (texto o {"clave": ...}) trae la marca NO
    CONFORME. Nunca lanza."""
    try:
        return any(isinstance(a, dict) and a.get("clave") == CLAVE_NO_CONFORME
                   for a in (avisos or []))
    except Exception:
        return False


def ciclo_no_conforme(ciclo) -> bool:
    """True si el ciclo guardado (dict o sqlite3.Row de `ciclos`) quedó NO
    CONFORME, según su columna avisos_ticket. Sin columna, vacía o dañada:
    False. Nunca lanza."""
    try:
        _, avisos = leer_avisos_ticket(_campo(ciclo, "avisos_ticket"))
    except Exception:
        return False
    return avisos_no_conforme(avisos)


# FC-08 (tanda 21): observación del ciclo por una Referencia sin lectura (carga
# sólida). Reemplaza la marca NO CONFORME para los ciclos nuevos; los guardados
# con CLAVE_NO_CONFORME se siguen leyendo e imprimiendo como quedaron.
# Aviso: {"clave": CLAVE_OBSERVACION_REFERENCIA, "sensor", "hora" (HH:MM),
# "fase" (fase del backend, p. ej. "ESTERILIZACION")}.
CLAVE_OBSERVACION_REFERENCIA = "ticket_ciclo.observacion_referencia"
# FC-12 (tanda 21): usuario identificado que canceló el ciclo. Aviso:
# {"clave": CLAVE_CANCELADO_POR, "usuario"}.
CLAVE_CANCELADO_POR = "ticket_ciclo.cancelado_por"
# A13 (tanda 28): secado corto tras el fallo. Aviso: {"clave":
# CLAVE_SECADO_TRAS_FALLO, "estado" (pendiente | hecho | sin_ruptura | omitido
# | cortado | sin_vacio), "segundos", "motivo"}; ver ProtocoloFallo. A13-M3
# (tanda 28b): "sin_vacio" = el vacío no se logró ni se sostuvo (nunca "hecho").
CLAVE_SECADO_TRAS_FALLO = "ticket_ciclo.secado_tras_fallo"
_ESTADOS_SECADO = ("pendiente", "hecho", "sin_ruptura", "omitido", "cortado", "sin_vacio")
# ENT-04/05/07 (tanda 31): líneas del pie con la confirmación sin entrega de la
# cámara. Avisos: {"clave": CLAVE_CONFIRMADO_FORZADO, "usuario", "motivo"},
# {"clave": CLAVE_CONFIRMADO_TRAS_PARO} y {"clave": CLAVE_ENTREGA_NO_REGISTRADA}
# (corte de energía durante la espera de la entrega; lo agrega el arranque).
CLAVE_CONFIRMADO_FORZADO = "ticket_ciclo.confirmado_forzado"
CLAVE_CONFIRMADO_TRAS_PARO = "ticket_ciclo.confirmado_tras_paro"
CLAVE_ENTREGA_NO_REGISTRADA = "ticket_ciclo.entrega_no_registrada"
# PAM-04 (6.4, 9-nov): línea informativa «Presión de trabajo: Psat + d kPa»
# que ESTERILIZACION anota al entrar (d en kPa, diferencia). DECISIÓN SIN
# CONFIRMAR. Va sin el rótulo «Aviso».
CLAVE_PRESION_TRABAJO = "ticket_ciclo.presion_trabajo"


def aviso_secado_tras_fallo(resultado) -> dict | None:
    """Aviso del pie para el resultado del secado tras fallo
    (estado.secado_tras_fallo) o None si no hay uno legible. Nunca lanza."""
    try:
        if not isinstance(resultado, dict) or resultado.get("estado") not in _ESTADOS_SECADO:
            return None
        segundos = resultado.get("segundos")
        if isinstance(segundos, bool) or not isinstance(segundos, (int, float)):
            segundos = None
        motivo = resultado.get("motivo")
        return {"clave": CLAVE_SECADO_TRAS_FALLO, "estado": resultado["estado"],
                "segundos": None if segundos is None else int(segundos),
                "motivo": motivo if isinstance(motivo, str) else None}
    except Exception:
        return None


def _linea_secado(aviso: dict, p) -> str:
    """«Secado tras fallo: 60 s» / «… omitido (carga líquida)» / ..."""
    from autoclave import i18n
    estado = aviso.get("estado") if aviso.get("estado") in _ESTADOS_SECADO else "pendiente"
    motivo = aviso.get("motivo")
    clave_motivo = _SECCION + "secado_motivo." + str(motivo)
    texto_motivo = (i18n.t(clave_motivo, p.idioma)
                    if isinstance(motivo, str) and i18n.existe(clave_motivo, p.idioma) else "---")
    segundos = aviso.get("segundos")
    segundos = (str(int(segundos)) if isinstance(segundos, (int, float))
                and not isinstance(segundos, bool) else "---")
    texto = i18n.t(_SECCION + "secado_estado." + estado, p.idioma,
                   segundos=segundos, motivo=texto_motivo)
    return f"{_t(p, 'secado_tras_fallo')}: {texto}"


def observaciones_referencia(avisos) -> list[dict]:
    """FC-08: [{sensor, hora, fase}] de las observaciones de Referencia de una
    lista de avisos, en orden. `fase` es la fase del backend tal como se
    guardó ("" si no se conoce). Nunca lanza; entradas mal formadas se omiten."""
    salida = []
    try:
        for a in avisos or []:
            if not (isinstance(a, dict) and a.get("clave") == CLAVE_OBSERVACION_REFERENCIA):
                continue
            salida.append({"sensor": str(a.get("sensor") or ""),
                           "hora": str(a.get("hora") or ""),
                           "fase": str(a.get("fase") or "")})
    except Exception:
        return []
    return salida


def ciclo_observaciones(ciclo) -> list[dict]:
    """FC-08: observaciones de Referencia de un ciclo guardado (columna
    avisos_ticket). Nunca lanza."""
    try:
        _, avisos = leer_avisos_ticket(_campo(ciclo, "avisos_ticket"))
    except Exception:
        return []
    return observaciones_referencia(avisos)


def _fase_ticket(fase, p: Presentacion) -> str:
    """Fase del backend en el idioma del ticket; sin traducción, tal cual."""
    try:
        from autoclave import i18n
        clave = _SECCION + "fase." + str(fase)
        if fase and i18n.existe(clave, p.idioma):
            return i18n.t(clave, p.idioma)
    except Exception:
        pass
    return str(fase or "---")


def _linea_aviso(aviso, p: Presentacion) -> str:
    """Una línea del pie para un aviso. La observación de Referencia (FC-08) y
    el usuario que canceló (FC-12) llevan su propio rótulo en vez de «Aviso»."""
    if isinstance(aviso, dict):
        clave = aviso.get("clave")
        try:
            if clave == CLAVE_OBSERVACION_REFERENCIA:
                from autoclave import i18n
                texto = i18n.t(clave, p.idioma, sensor=aviso.get("sensor") or "---",
                               hora=aviso.get("hora") or "--:--",
                               fase=_fase_ticket(aviso.get("fase"), p))
                return f"{_t(p, 'observacion')}: {texto}"
            if clave == CLAVE_CANCELADO_POR:
                return f"{_t(p, 'cancelado_por')}: {aviso.get('usuario') or '---'}"
            if clave == CLAVE_SECADO_TRAS_FALLO:
                return _linea_secado(aviso, p)
            if clave == CLAVE_PRESION_TRABAJO:
                from autoclave import i18n
                return i18n.t(clave, p.idioma, d=aviso.get("d") or "---")
            if clave in (CLAVE_CONFIRMADO_FORZADO, CLAVE_CONFIRMADO_TRAS_PARO,
                         CLAVE_ENTREGA_NO_REGISTRADA):
                from autoclave import i18n
                return i18n.t(clave, p.idioma, usuario=aviso.get("usuario") or "---",
                              motivo=aviso.get("motivo") or "---")
        except Exception:
            return str(aviso)
    return f"{_t(p, 'aviso')}: {aviso_ticket(aviso, p)}"


def linea_observacion(observacion: dict, p: Presentacion) -> str:
    """FC-08 (tanda 21): «Observación: {sensor} sin lectura desde HH:MM
    ({fase})» de una observación de observaciones_referencia (la misma línea
    del ticket; la usa también el correo). Nunca lanza."""
    return _linea_aviso({"clave": CLAVE_OBSERVACION_REFERENCIA, **(observacion or {})}, p)


def _t(p: Presentacion, clave: str, **params) -> str:
    from autoclave import i18n
    return i18n.t(_SECCION + clave, p.idioma, **params)


# X9 (D9-13.4): nombre de un programa de fábrica en el idioma vigente.
# (cycle_id, nombre guardado) -> clave del catálogo o None; lo fija el backend.
_resolutor_nombre = None


def fijar_resolutor_nombre(resolutor) -> None:
    global _resolutor_nombre
    _resolutor_nombre = resolutor


def nombre_ciclo(meta: dict, p: Presentacion) -> str:
    """El nombre guardado; si es el de un programa de fábrica sin cambiar,
    el del catálogo en el idioma del ticket (D-14). Nunca lanza."""
    nombre = meta.get("nombre_ciclo") or ""
    try:
        if _resolutor_nombre is not None:
            from autoclave import i18n
            clave = _resolutor_nombre(meta.get("tipo_ciclo") or "", nombre)
            if clave and i18n.existe(clave, p.idioma):
                return i18n.t(clave, p.idioma)
    except Exception:
        pass
    return nombre


def aviso_ticket(aviso, p: Presentacion) -> str:
    """Una línea de aviso del pie: texto (ciclos anteriores) o, desde X9,
    {"clave": ..., parámetros} armado en el idioma y la unidad del ticket
    (temperatura en °C guardada; el ticket es cp437, sin "°")."""
    if isinstance(aviso, str):
        return aviso
    try:
        from autoclave import i18n
        params = {k: v for k, v in aviso.items() if k != "clave"}
        # E12 (tanda 12, C-13.5): toda temperatura (temp, temp_min, temp_max)
        for k in [k for k in params if k == "temp" or k.startswith("temp_")]:
            v = params[k]
            params[k] = (f"{_temp(float(v), p):.1f} {_simbolo_t(p)}"
                         if isinstance(v, (int, float)) and not isinstance(v, bool) else "---")
        return i18n.t(str(aviso["clave"]), p.idioma, **params)
    except Exception:
        return str(aviso)


def _simbolo_t(p: Presentacion) -> str:
    return p.temperatura                 # "C" o "F" (cp437, sin °)


def _simbolo_p(p: Presentacion) -> str:
    return "psig" if p.presion == "psi" else p.presion


def _temp(v, p: Presentacion) -> float:
    return u.temp_a_mostrar(v, p.temperatura)


def resultado_ticket(resultado: str | None, p: Presentacion | None = None) -> str:
    """Resultado en el idioma del ticket. En español, el código tal cual (como
    siempre). X9 (D9-13.4): FALLO_<FASE> en inglés traduce también la fase."""
    p = p or presentacion_actual()
    r = resultado or ""
    if p.idioma == "es":
        return r
    try:
        from autoclave import i18n
        if r in _RESULTADOS:
            return _t(p, f"resultado.{r}")
        for clave in _RESULTADOS:
            if r.startswith(clave + "_"):
                fase = r[len(clave) + 1:]
                params = {}
                # FALLO_PUERTA_<n>_<causa> (CicloState._verificar_puertas)
                m = re.fullmatch(r"PUERTA_(\d+)_([A-Z_]+)", fase)
                if m:
                    fase, params = f"PUERTA_{m.group(2)}", {"n": m.group(1)}
                if i18n.existe(f"{_SECCION}fase.{fase}", p.idioma):
                    return _t(p, "resultado_fase", resultado=_t(p, f"resultado.{clave}"),
                              fase=_t(p, f"fase.{fase}", **params))
                return _t(p, f"resultado.{clave}") + r[len(clave):]
    except Exception:
        pass
    return r


def motivo_ticket(codigo: str | None, motivo: str | None,
                  p: Presentacion | None = None) -> str | None:
    """Línea de motivo del ticket térmico: solo código y título (spec §5.4),
    en el idioma vigente. Ciclos anteriores al catálogo (sin codigo_fallo)
    conservan su motivo. MES-04 (tanda 23): el código se imprime con
    codigo_visible() (TARJETA_<x> como MODULO_ES_<x>; el guardado no cambia)."""
    definicion = CATALOGO.get(codigo or "")
    if definicion is not None:
        titulo = definicion.titulo
        idioma = (p or presentacion_actual()).idioma
        if idioma != "es":
            try:
                from autoclave.core.runtime import alarmas_i18n
                titulo = alarmas_i18n.textos(definicion, {}, idioma)["titulo"]
            except Exception:
                pass
        return f"{codigo_visible(definicion.codigo)} - {titulo}"
    return texto_con_codigos_visibles(motivo) or None


def _campo(fila, clave):
    """Lee una clave de dict o sqlite3.Row; None si no existe."""
    try:
        return fila[clave]
    except (KeyError, IndexError):
        return None

_MESES = {
    1: "ENE", 2: "FEB", 3: "MAR", 4: "ABR", 5: "MAY", 6: "JUN",
    7: "JUL", 8: "AGO", 9: "SEP", 10: "OCT", 11: "NOV", 12: "DIC",
}


# Ancho del ticket térmico en columnas (el resumen por periodo usa el mismo).
ANCHO_TICKET = 24


def lineas_rotulo(rotulo: str, valor, ancho: int = ANCHO_TICKET) -> list[str]:
    """"Rótulo: valor" en una línea si cabe; si no, el rótulo solo y el valor
    debajo, en trozos de `ancho` (M1, tanda 7: "SPK-SAT 2000H2-LAB", 18
    caracteres, no cabe junto a "Modelo: " en 24 columnas y la impresora lo
    partía o el resumen lo cortaba)."""
    valor = "" if valor is None else str(valor)
    linea = f"{rotulo}: {valor}"
    if len(linea) <= ancho:
        return [linea]
    return [f"{rotulo}:"] + [valor[i:i + ancho] for i in range(0, len(valor), ancho)]


def lineas_version(rotulo: str, valor, ancho: int = ANCHO_TICKET) -> list[str]:
    """Como `lineas_rotulo`, pero una versión larga (VER-05: "1.0.0-alpha.2.dev+g1a2b3c4",
    "1.0.0-alpha.1 (1a2b3c4)") se parte antes del "+" o del " (" en lugar de a
    ciegas en la columna `ancho`."""
    valor = "" if valor is None else str(valor)
    if len(f"{rotulo}: {valor}") <= ancho:
        return [f"{rotulo}: {valor}"]
    if len(valor) <= ancho:
        return [f"{rotulo}:", valor]
    for sep in (" (", "+"):
        i = valor.find(sep)
        if i > 0:
            trozos = [valor[:i], valor[i:].strip()]
            break
    else:
        trozos = [valor]
    return [f"{rotulo}:"] + [t[j:j + ancho] for t in trozos for j in range(0, len(t), ancho)]


# RCB-06.2 (registro de la carga): elementos impresos como máximo en la
# tirilla; el resto se resume en una línea (DECISIÓN SIN CONFIRMAR: 15; con 24
# columnas un nombre suele ocupar 2 líneas). El PDF y el correo llevan siempre
# la lista completa.
MAX_ELEMENTOS_CARGA_TICKET = 15
_SEPARADOR = "------------------------"


def _partir(texto: str, ancho: int, sangria: int) -> list[str]:
    """Parte `texto` en líneas de `ancho` columnas por palabras, sin recortar:
    una palabra más larga que la línea se parte por caracteres. Las líneas de
    continuación llevan `sangria` espacios."""
    lineas, actual = [], ""
    for palabra in texto.split(" "):
        if not actual:
            actual = (" " * sangria if lineas else "") + palabra
        elif len(actual) + 1 + len(palabra) <= ancho or len(palabra) > ancho - sangria:
            # cabe, o no cabría ni sola en una línea: sigue aquí y se parte
            actual += " " + palabra
        else:
            lineas.append(actual)
            actual = " " * sangria + palabra
        while len(actual) > ancho:
            lineas.append(actual[:ancho])
            actual = " " * sangria + actual[ancho:]
    if actual.strip():
        lineas.append(actual)
    return lineas


def lineas_carga(carga, p: Presentacion | None = None, ancho: int = ANCHO_TICKET) -> list[str]:
    """RCB-06.1/06.2: bloque «CARGA» del encabezado según el modo de impresión
    guardado con el ciclo (`carga["impresion"]`): `ninguna` (o sin carga) no
    imprime nada; `lote`, el lote; `lote_elementos`, el lote y una línea por
    elemento («Nx nombre» o «Nx código (sin catálogo)»), partida al ancho del
    ticket sin recortar, hasta MAX_ELEMENTOS_CARGA_TICKET y luego «... y N más
    (ver reporte)». Un modo desconocido se trata como `lote_elementos`
    (falla hacia mostrar más). Nunca lanza."""
    p = p or presentacion_actual()
    try:
        if not isinstance(carga, dict) or not carga.get("lote"):
            return []
        modo = carga.get("impresion")
        if modo == "ninguna":
            return []
        lineas = [_SEPARADOR, _t(p, "carga"),
                  *lineas_rotulo(_t(p, "lote"), carga["lote"], ancho)]
        if modo != "lote":
            elementos = [e for e in carga.get("elementos") or [] if isinstance(e, dict)]
            for e in elementos[:MAX_ELEMENTOS_CARGA_TICKET]:
                prefijo = f"{int(e.get('cantidad') or 0)}x "
                nombre = e.get("nombre")
                texto = (nombre if isinstance(nombre, str) and nombre
                         else f"{e.get('codigo', '')} ({_t(p, 'sin_catalogo')})")
                lineas += _partir(prefijo + texto, ancho, len(prefijo))
            resto = len(elementos) - MAX_ELEMENTOS_CARGA_TICKET
            if resto > 0:
                lineas += _partir(_t(p, "carga_mas", n=resto), ancho, 2)
        lineas.append(_SEPARADOR)
        return lineas
    except Exception:
        return []


# RAC-02 (8-dic, pedido de Cristian Cubides): historial de alarmas del ciclo en
# el ticket. Tope en la tirilla de 58 mm; el PDF lleva la lista completa.
MAX_ALARMAS_TICKET = 20


def titulo_alarma(fila, idioma: str = "es") -> str:
    """Título de una fila de alarmas_historial en `idioma`: el del catálogo
    (traducido si hay texto en ese idioma) o, si el código no está en el
    catálogo, el título guardado. Nunca lanza."""
    codigo = str(_campo(fila, "codigo") or "")
    guardado = str(_campo(fila, "titulo") or "")
    definicion = CATALOGO.get(codigo)
    if definicion is None:
        return guardado
    titulo = definicion.titulo
    if idioma != "es":
        try:
            from autoclave.core.runtime import alarmas_i18n
            titulo = alarmas_i18n.textos(definicion, {}, idioma)["titulo"]
        except Exception:
            pass
    return titulo or guardado


def hora_alarma(valor) -> str:
    """HH:MM:SS de un sello ISO; "--:--:--" si no se puede leer."""
    try:
        return datetime.fromisoformat(str(valor)).strftime("%H:%M:%S")
    except (ValueError, TypeError):
        return "--:--:--"


def alarmas_validas(alarmas) -> list[dict]:
    """Las filas de alarmas_historial utilizables (dict con código), en el
    orden recibido; cualquier otra cosa se descarta. Nunca lanza."""
    if not isinstance(alarmas, (list, tuple)):
        return []
    return [a for a in alarmas if isinstance(a, dict) and _campo(a, "codigo")]


def _partir_codigo(codigo: str, ancho: int) -> list[str]:
    """Parte un código largo (p. ej. MODULO_ES_CONFIG_SEGURIDAD) tras un «_»
    para que se lea; un tramo sin «_» más largo que la línea, por caracteres."""
    tramos = [t + "_" for t in codigo.split("_")]
    tramos[-1] = tramos[-1][:-1]
    lineas, actual = [], ""
    for t in tramos:
        if actual and len(actual) + len(t) > ancho:
            lineas.append(actual)
            actual = ""
        actual += t
        while len(actual) > ancho:
            lineas.append(actual[:ancho])
            actual = actual[ancho:]
    if actual:
        lineas.append(actual)
    return lineas


def lineas_alarmas(alarmas, p: Presentacion | None = None, ancho: int = ANCHO_TICKET) -> list[str]:
    """RAC-02: bloque «ALARMAS DEL CICLO» del pie, solo si el ciclo tuvo
    alarmas: por alarma, «HH:MM:SS CÓDIGO» (código visible, MES-04) y el
    título partido al ancho con sangría 2, sin recortar; hasta
    MAX_ALARMAS_TICKET y luego «... y N más (ver reporte)». Nunca lanza."""
    p = p or presentacion_actual()
    try:
        filas = alarmas_validas(alarmas)
        if not filas:
            return []
        lineas = [_SEPARADOR, _t(p, "alarmas_ciclo")]
        for a in filas[:MAX_ALARMAS_TICKET]:
            hora = hora_alarma(_campo(a, "aparecida"))
            codigo = codigo_visible(str(_campo(a, "codigo")))
            if len(hora) + 1 + len(codigo) <= ancho:
                lineas.append(f"{hora} {codigo}")
            else:
                # código largo: en su propia línea (partido solo si no cabe)
                lineas.append(hora)
                lineas += ["  " + l for l in _partir_codigo(codigo, ancho - 2)]
            titulo = titulo_alarma(a, p.idioma)
            if titulo:
                lineas += ["  " + l for l in _partir(titulo, ancho - 2, 0)]
        resto = len(filas) - MAX_ALARMAS_TICKET
        if resto > 0:
            lineas += _partir(_t(p, "carga_mas", n=resto), ancho, 2)
        return lineas
    except Exception:
        return []


def _lineas_identidad(meta: dict, p: Presentacion) -> list[str]:
    """Serie y modelo del encabezado. Fabricación: las líneas de siempre.
    Automatización (meta con `serie_original` y `modelo_original`): serie y
    modelo originales y «Serial Especifika: SNAANNNN»; cada uno pasa a la línea
    siguiente si no cabe en las 24 columnas."""
    from autoclave.installation.identidad import identidad_de_meta, rotulo_serial_especifika
    ident = identidad_de_meta(meta)
    if ident["serial_especifika"] is None:
        return [f"{_t(p, 'serie')}: {meta.get('serie', '')}",
                *lineas_rotulo(_t(p, 'modelo'), meta.get('modelo', ''))]
    return [*lineas_rotulo(_t(p, 'serie'), ident["serie"]),
            *lineas_rotulo(rotulo_serial_especifika(p.idioma), ident["serial_especifika"]),
            *lineas_rotulo(_t(p, 'modelo'), ident["modelo"])]


def format_header(meta: dict, p: Presentacion | None = None) -> str:
    """Encabezado del ticket (todo lo previo a las filas de lecturas)."""
    p = p or presentacion_actual()
    meses = _MESES_EN if p.idioma == "en" else _MESES
    fi = meta.get("fecha_inicio") or ""
    try:
        t0          = datetime.fromisoformat(fi)
        fecha_str   = f"{t0.day:02d}/{meses[t0.month]}/{t0.year}"
        hora_inicio = t0.strftime("%H:%M:%S")
    except (ValueError, TypeError, KeyError):
        fecha_str = hora_inicio = "---"

    numero   = f"{meta.get('numero_ciclo', 0):06d}"
    temp_e   = meta.get("temp_esterilizacion")
    if p.temperatura != "C" and temp_e not in (None, ""):
        try:                             # siempre se guarda en °C (también como texto)
            temp_e = f"{_temp(float(temp_e), p):.1f}"
        except (TypeError, ValueError):
            temp_e = "---"               # nunca un valor en °C con símbolo F
    temp_e   = "" if temp_e is None else temp_e
    tiempo_e = meta.get("tiempo_esterilizacion") or ""
    st, sp = _simbolo_t(p), _simbolo_p(p)
    # I3: la cabecera dice las unidades usadas (kPa/bar/mbar absolutos; psig con "v" = inHg de vacío)
    unidades = f"{_t(p, 'unidades')}: {st}, {sp}" + (f" {_t(p, 'abs')}" if p.presion != "psi"
                                                    else f" ({_t(p, 'vacio')})")

    lines = [
        " ",
        "------------------------",
        f"{_t(p, 'fecha')}: {fecha_str}",
        f"{_t(p, 'hora')}:  {hora_inicio}",
        *_lineas_identidad(meta, p),
        *lineas_version(_t(p, 'software'), meta.get('version_sw', '')),
        f"{_t(p, 'ciclo')}: {numero}",
        nombre_ciclo(meta, p),
        f"({meta.get('tipo_ciclo') or ''})",
        f"{_t(p, 'temp_ester')}: {temp_e} {st}",
        f"{_t(p, 'tiempo_ester')}: {tiempo_e} min",
    ]
    if p != _POR_DEFECTO:
        lines.append(unidades)
    # T29-07: con F0 activo, el objetivo del programa (meta["f0_activo"]);
    # sin F0 activo el encabezado queda idéntico
    # F0E (12-dic): con «solo F0» la línea lo dice (el tiempo no rige)
    if meta.get("f0_activo"):
        clave = "f0_solo" if meta.get("f0_criterio") == "solo_f0" else "f0_activo"
        lines.append(_t(p, clave, objetivo=_texto_f0_objetivo(meta.get("f0_objetivo"))))
    # T8 (§7.6): ciclo sin base de datos, sin operador registrado
    if meta.get("sin_registro"):
        lines.append(_t(p, "sin_bd"))
    # P4 (D-14.4): en la reimpresión ya se sabe; el ticket en vivo lo lleva
    # en la primera línea del pie (el encabezado se imprime al iniciar)
    if meta.get("no_conforme"):
        lines.append(_t(p, "no_conforme_marca"))
    # RCB-06.1: bloque de la carga antes de las columnas de lecturas
    lines += lineas_carga(meta.get("carga"), p)
    # TIR-06/01: leyenda de las columnas y cabecera de la tabla (32 columnas)
    columnas = columnas_validas(meta.get("columnas")) or columnas_legadas()
    lines += lineas_leyenda(columnas, p)
    lines += lineas_cabecera_tabla(columnas, p)
    return "\n".join(lines)


# ── TIR-01..08: tabla de lecturas con las entradas mostradas ──────────────
# Ancho imprimible de 48 mm con la letra de fábrica (como el ticket de
# arranque). Fase y hora (11) y una columna de 6 por sonda, cada una precedida
# de «│»: 11 + 3 × (1 + 6) = 32. Con menos sondas, más angosta. El texto no
# lleva bytes de control (TIR-08): la interlínea la pone para_impresora().
ANCHO_TABLA = 32
ANCHO_FASE_HORA = 11
ANCHO_CELDA = 6
VERTICAL, HORIZONTAL, CRUCE, PUNTO = "│", "─", "┼", "·"   # │ ─ ┼ ·
# TIR-02: interlínea de las líneas de la tabla para que las verticales salgan
# continuas (ESC 3 n, en puntos de 1/203"). DECISIÓN SIN CONFIRMAR hasta el banco.
INTERLINEA_TABLA_PUNTOS = 24
ESC_INTERLINEA_TABLA = "\x1b3" + chr(INTERLINEA_TABLA_PUNTOS)
ESC_INTERLINEA_FABRICA = "\x1b2"


def columnas_validas(columnas) -> list[dict] | None:
    """Lista de 1 a 3 columnas ({clave, tipo "temp"|"pres", nombre, principal})
    o None si `columnas` (lista o su texto JSON) no es válida. Nunca lanza."""
    try:
        if isinstance(columnas, str):
            columnas = json.loads(columnas) if columnas.strip() else None
        if not isinstance(columnas, list) or not 1 <= len(columnas) <= 3:
            return None
        salida = []
        for c in columnas:
            if not isinstance(c, dict) or c.get("tipo") not in ("temp", "pres") \
                    or not isinstance(c.get("clave"), str):
                return None
            salida.append({"clave": c["clave"], "tipo": c["tipo"],
                           "principal": c.get("principal") is True,
                           "nombre": c.get("nombre")})
        return salida
    except Exception:
        return None


def columnas_legadas(principal: str = "temp_camara", campo_temp: str = "temp_camara") -> list[dict]:
    """TIR-07: columnas de un ciclo guardado antes de TIR (o de quien no pasa
    columnas): la Principal como T1 y pres_camara como P1, leídas de los
    campos de siempre de la lectura."""
    from autoclave.core.runtime import columnas_ticket as ct
    t1, p1 = ct.columnas_por_omision(principal)
    return [{**t1, "campo": campo_temp}, {**p1, "campo": "pres_camara"}]


def columnas_de_ciclo(ciclo) -> list[dict]:
    """Columnas con que se imprimió un ciclo guardado. Con la lista guardada al
    iniciar (TIR-07), sus valores van en valor_1..valor_3 de cada lectura; un
    ciclo viejo, la Principal (temp_principal; sin asignación de sensores,
    temp_camara, que era lo impreso entonces) y pres_camara. Nunca lanza."""
    guardadas = columnas_validas(_campo(ciclo, "columnas_ticket"))
    if guardadas:
        return [{**c, "campo": f"valor_{i}"} for i, c in enumerate(guardadas, start=1)]
    from autoclave.core.runtime import columnas_ticket as ct
    principal, campo = ct.PRINCIPAL_POR_OMISION, "temp_camara"
    try:
        asignacion = _campo(ciclo, "asignacion_sensores")
        if isinstance(asignacion, str) and asignacion.strip():
            from autoclave.core.managers import gestion_programas as gp
            from autoclave.core.runtime import sensores_ciclo as sc
            roles = json.loads(asignacion)
            sensor = next((s for s, r in roles.items() if r == sc.PRINCIPAL), None)
            principal = gp.AI_DE_SENSOR.get(sensor, ct.PRINCIPAL_POR_OMISION)
            campo = "temp_principal"
    except Exception:
        pass
    return columnas_legadas(principal, campo)


def rotulos(columnas) -> list[str]:
    """T1, T2, T3 / P1, P2, P3 por tipo en el orden de las columnas."""
    cuenta = {"temp": 0, "pres": 0}
    salida = []
    for c in columnas:
        cuenta[c["tipo"]] += 1
        salida.append(("T" if c["tipo"] == "temp" else "P") + str(cuenta[c["tipo"]]))
    return salida


def _nombre_columna(c: dict, p: Presentacion) -> str:
    nombre = c.get("nombre")
    if isinstance(nombre, dict):
        for idioma in (p.idioma, "es", "en"):
            if isinstance(nombre.get(idioma), str) and nombre[idioma]:
                return nombre[idioma]
    if isinstance(nombre, str) and nombre:
        return nombre
    from autoclave.core.runtime import columnas_ticket as ct
    return ct.nombre_pantalla(c.get("clave") or "", p.idioma)


def lineas_leyenda(columnas, p: Presentacion | None = None) -> list[str]:
    """TIR-06: «T1: <nombre de pantalla>» por columna; la Principal con
    «(control)». Si no cabe en 32 columnas pasa a la línea siguiente sin
    recortar (lineas_rotulo)."""
    p = p or presentacion_actual()
    lineas = []
    for rotulo, c in zip(rotulos(columnas), columnas):
        nombre = _nombre_columna(c, p)
        if c.get("principal"):
            nombre = f"{nombre} {_t(p, 'marca_control')}"
        lineas += lineas_rotulo(rotulo, nombre, ANCHO_TABLA)
    return lineas


def _unidad_columna(c: dict, p: Presentacion) -> str:
    return (_simbolo_t(p) if c["tipo"] == "temp" else _simbolo_p(p))[:ANCHO_CELDA]


def lineas_cabecera_tabla(columnas, p: Presentacion | None = None) -> list[str]:
    """TIR-01: rótulos, unidades y línea de caja (3 líneas del mismo ancho)."""
    p = p or presentacion_actual()
    izquierda = f"F  {_t(p, 'hora')}".ljust(ANCHO_FASE_HORA)[:ANCHO_FASE_HORA]
    return [
        " " * ANCHO_FASE_HORA + "".join(VERTICAL + r.center(ANCHO_CELDA) for r in rotulos(columnas)),
        izquierda + "".join(VERTICAL + _unidad_columna(c, p).rjust(ANCHO_CELDA) for c in columnas),
        HORIZONTAL * ANCHO_FASE_HORA + "".join(CRUCE + HORIZONTAL * ANCHO_CELDA for _ in columnas),
    ]


def linea_separador_fase(columnas) -> str:
    """TIR-05: línea punteada con las «│» en su sitio, antes de la primera
    fila de una fase nueva."""
    return PUNTO * ANCHO_FASE_HORA + "".join(VERTICAL + PUNTO * ANCHO_CELDA for _ in columnas)


def cambio_de_fase(anterior, actual) -> bool:
    """TIR-05: True si cambió el código de fase; nunca antes de la primera fila
    del ciclo (`anterior` None)."""
    if anterior is None:
        return False
    return str(anterior or "").strip() != str(actual or "").strip()


_SIN_LECTURA = "---".rjust(ANCHO_CELDA)


def _celda(texto: str) -> str:
    # un valor que no cabe en 6 (imposible con los rangos de las sondas) no
    # corre las columnas
    return texto.rjust(ANCHO_CELDA) if len(texto) <= ANCHO_CELDA else "*" * ANCHO_CELDA


def _finito(v) -> bool:
    return (isinstance(v, (int, float)) and not isinstance(v, bool)
            and v == v and v not in (float("inf"), float("-inf")))


def _celda_temp(v, p: Presentacion) -> str:
    """TIR-03: sin ceros a la izquierda, un decimal."""
    if not _finito(v):
        return _SIN_LECTURA
    return _celda(f"{_temp(v, p):.1f}")


def _celda_pres(v, p: Presentacion) -> str:
    """TIR-03: con los decimales de cada unidad (u.DECIMALES); psig con «v» de
    vacío (inHg); psi sin P_atm, sin número."""
    if not _finito(v):
        return _SIN_LECTURA
    if p.presion == "kPa":
        return _celda(f"{v:.1f}")
    valor, simbolo = u.pres_a_mostrar(v, p.presion, p.p_atm)
    if valor is None:
        return _SIN_LECTURA               # psi sin P_atm: nunca un número inventado
    d = u.DECIMALES.get(simbolo, 1)
    return _celda(f"{valor:.{d}f}" + ("v" if simbolo == "inHg" else ""))


def _valores_fila(lectura: dict, columnas) -> list:
    """Valores de la fila: `valores` (en vivo) o el campo de cada columna."""
    vals = lectura.get("valores") if isinstance(lectura, dict) else None
    if isinstance(vals, (list, tuple)):
        return [vals[i] if i < len(vals) else None for i in range(len(columnas))]
    return [_campo(lectura, c.get("campo") or f"valor_{i}")
            for i, c in enumerate(columnas, start=1)]


def format_row(lectura: dict, p: Presentacion | None = None, columnas=None) -> str:
    """TIR-01/03/04: una fila de la tabla («PH 00:00:00│  95.3│ 101.8»).
    `columnas`: las del ciclo; sin ellas, la Principal (campo `temp_camara`) y
    `pres_camara`, como antes."""
    p = p or presentacion_actual()
    columnas = columnas or columnas_legadas()
    fase = str(_campo(lectura, "fase_codigo") or "").strip()[:2].ljust(2)
    ts = str(_campo(lectura, "timestamp_rel") or "")
    izquierda = f"{fase} {ts}".ljust(ANCHO_FASE_HORA)[:ANCHO_FASE_HORA]
    celdas = [(_celda_temp(v, p) if c["tipo"] == "temp" else _celda_pres(v, p))
              for c, v in zip(columnas, _valores_fila(lectura, columnas))]
    return izquierda + "".join(VERTICAL + celda for celda in celdas)


def es_linea_tabla(linea: str) -> bool:
    return VERTICAL in linea or CRUCE in linea


def para_impresora(texto: str) -> str:
    """TIR-02/08: el texto tal como va a la impresora. Cada tramo de líneas de
    la tabla va entre ESC 3 n (interlínea de 24 puntos, verticales continuas)
    y ESC 2 (la de fábrica), y un trabajo con tabla termina siempre en ESC 2
    con su último salto de línea antes: un corte o un trabajo intercalado
    nunca queda con la interlínea cambiada. Un texto sin tabla sale igual
    (ningún otro ticket cambia de bytes)."""
    if not any(es_linea_tabla(l) for l in texto.split("\n")):
        return texto
    if not texto.endswith("\n"):
        texto += "\n"
    salida, en_tabla = [], False
    for linea in texto.split("\n")[:-1]:
        tabla = es_linea_tabla(linea)
        if tabla and not en_tabla:
            salida.append(ESC_INTERLINEA_TABLA)
        elif not tabla and en_tabla:
            salida.append(ESC_INTERLINEA_FABRICA)
        en_tabla = tabla
        salida.append(linea + "\n")
    salida.append(ESC_INTERLINEA_FABRICA)
    return "".join(salida)


def sin_control(texto: str) -> str:
    """Quita lo que agrega para_impresora (pruebas y diagnóstico)."""
    return texto.replace(ESC_INTERLINEA_TABLA, "").replace(ESC_INTERLINEA_FABRICA, "")


def temp_final_de(lecturas, columnas):
    """Temperatura del pie: la última lectura de la Principal (como el ticket
    en vivo). Sin columna Principal, la primera de temperatura."""
    col = next((c for c in columnas if c.get("principal")),
               next((c for c in columnas if c["tipo"] == "temp"), None))
    if col is None:
        return None
    i = columnas.index(col)
    for r in reversed(list(lecturas or [])):
        v = _valores_fila(r, columnas)[i]
        if _finito(v):
            return v
    return None


def format_footer(resultado: str, fecha_fin: str, temp_final=None, motivo: str | None = None,
                   f0_total: float | None = None, avisos: list | None = None,
                   operador: str | None = None, p: Presentacion | None = None,
                   sin_datos_s: float | None = None, alarmas=None,
                   f0_exposicion: float | None = None) -> str:
    """Pie del ticket (todo lo posterior a las filas de lecturas).
    `alarmas` (RAC-02): filas de alarmas_historial del ciclo; el bloque
    «ALARMAS DEL CICLO» sale solo si hay alguna.
    `sin_datos_s` (T2-a, tanda 7): segundos del ciclo sin datos del módulo E/S
    (tolerancia por DI vencida); se anota solo si hubo alguno."""
    p = p or presentacion_actual()
    try:
        hora_fin = datetime.fromisoformat(fecha_fin).strftime("%H:%M:%S")
    except (ValueError, TypeError):
        hora_fin = "---"

    temp_final_s = f"{_temp(temp_final, p):.0f}" if temp_final is not None else "---"

    lines = [
        f"{_t(p, 'temp_final')}: {temp_final_s} {_simbolo_t(p)}",
        f"{_t(p, 'estado')}: {resultado_ticket(resultado, p)}",
    ]
    # P4 (tanda 16, D-14.4): primera línea destacada del pie, en vivo y al
    # reimprimir, cuando el ciclo quedó NO CONFORME (Referencia sin verificar)
    if avisos_no_conforme(avisos):
        lines.insert(0, _t(p, "no_conforme_marca"))
    if motivo:
        # MES-04: también un motivo guardado de texto libre (ciclos viejos)
        lines.append(f"{_t(p, 'motivo')}: {texto_con_codigos_visibles(motivo)}")
    # T2-c (tanda 7, decisión 1.3 de Cristian Cubides; antes P-9 solo INTERRUMPIDO):
    # todo ciclo que no terminó COMPLETADO (FALLO_*, CANCELADO, EMERGENCIA,
    # INTERRUMPIDO, SENSOR_AUSENTE...) lleva la marca, en vivo y al
    # reimprimir. Un resultado vacío o desconocido también (falla segura).
    # SAF-05 (revisión Q1): igualdad exacta; "COMPLETADO" es el único valor
    # real (CicloState lo fija en estado.fase_ciclo y CycleLogger cierra con él)
    if str(resultado or "") != "COMPLETADO":
        lines.append(_t(p, "no_esteril"))
    lines += _lineas_f0(f0_total, f0_exposicion, p)
    if (isinstance(sin_datos_s, (int, float)) and not isinstance(sin_datos_s, bool)
            and sin_datos_s > 0):
        lines.append(f"{_t(p, 'sin_datos')}: {sin_datos_s:.0f} s")
    for aviso in avisos or []:
        lines.append(_linea_aviso(aviso, p))
    bloque_alarmas = lineas_alarmas(alarmas, p)
    if bloque_alarmas:
        lines += bloque_alarmas + [_SEPARADOR]
    lines += [
        f"{_t(p, 'hora_fin')}: {hora_fin}",
        # O1 (tanda 3): el operador del ciclo; sin él queda la línea para firmar
        f"{_t(p, 'operador')}: {operador}" if operador else f"{_t(p, 'operador')}: ____________",
        "------------------------",
    ] + [""] * 5  # avance de papel en blanco para poder cortar sin abrir la tapa
    return "\n".join(lines)


def _lineas_f0(f0_total, f0_exposicion, p) -> list[str]:
    """F0E-03 (12-dic): «F0 exposición» (el que decide el fin con criterio F0,
    Calentamiento + Esterilización) y «F0 total» (todo el ciclo); cada una
    solo si se guardó."""
    lineas = []
    if _f0_guardado(f0_exposicion) is not None:
        lineas.append(f"{_t(p, 'f0_exposicion')}: {f0_exposicion:.1f} min")
    if _f0_guardado(f0_total) is not None:
        lineas.append(f"{_t(p, 'f0_total')}: {f0_total:.1f} min")
    return lineas


def lineas_resultado(resultado: str | None, motivo: str | None,
                     f0_total: float | None = None, p: Presentacion | None = None,
                     f0_exposicion: float | None = None) -> list[str]:
    """ENT-06 (tanda 31): líneas impresas en el instante del resultado, tras
    su fila «E»: si no es COMPLETADO, «Error de ciclo: {motivo}» (sin motivo,
    el resultado) y «F0 total» si el ciclo tenía F0. COMPLETADO: ninguna."""
    p = p or presentacion_actual()
    if str(resultado or "") == "COMPLETADO":
        return []
    texto = texto_con_codigos_visibles(motivo) if motivo else resultado_ticket(resultado, p)
    lineas = [f"{_t(p, 'error_ciclo')}: {texto or '---'}"]
    lineas += _lineas_f0(f0_total, f0_exposicion, p)
    return lineas


def _f0_guardado(valor) -> float | None:
    """f0_final de la base: solo se guarda si el ciclo tenía F0 activo."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return float(valor)


def _texto_f0_objetivo(valor) -> str:
    """T29-07: objetivo de F0 para el encabezado ("---" si no es un número)."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return "---"
    return f"{valor:g}"


def f0_objetivo_de_programa(programa) -> float | None:
    """T29-07: globals.F0_objetivo de un programa (Cycle) o de su instantánea
    (dict con "parameters", o el texto JSON de `programa_json`); None si no se
    puede leer. Nunca lanza."""
    try:
        if isinstance(programa, str):
            programa = json.loads(programa)
        if isinstance(programa, dict):
            hoja = ((programa.get("parameters") or {}).get("globals") or {}).get("F0_objetivo")
            valor = hoja.get("value") if isinstance(hoja, dict) else None
        else:
            valor = programa.get_param("globals", "F0_objetivo")
    except Exception:
        return None
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return float(valor)


def criterio_de_programa(programa) -> str | None:
    """F0E: criterio de fin de la instantánea de un programa (dict, texto
    JSON o Cycle); un programa anterior al 12-dic lo deriva de globals.F0.
    None si no se puede leer. Nunca lanza."""
    try:
        if isinstance(programa, str):
            programa = json.loads(programa)
        parametros = (programa.get("parameters") if isinstance(programa, dict)
                      else getattr(programa, "parameters", None))
        if not isinstance(parametros, dict):
            return None
        from autoclave.core.managers.catalogo_parametros import criterio_fin
        return criterio_fin(parametros)
    except Exception:
        return None


def _meta_f0(ciclo) -> dict:
    """T29-07 (reimpresión, PDF y correo): F0 activo si el programa del ciclo
    tenía F0 como criterio de fin (F0E; antes de F0E, globals.F0) y el ciclo
    guardó F0 (solo en laboratorio); el objetivo sale de la instantánea del
    programa. {} sin F0 como criterio: encabezado igual."""
    if (_f0_guardado(_campo(ciclo, "f0_final")) is None
            and _f0_guardado(_campo(ciclo, "f0_exposicion")) is None):
        return {}
    criterio = criterio_de_programa(_campo(ciclo, "programa_json"))
    if criterio is None:
        # instantánea ilegible: como antes de F0E (f0_final solo con F0 activo)
        criterio = "tiempo_y_f0"
    if criterio == "tiempo":
        return {}
    return {"f0_activo": True, "f0_criterio": criterio,
            "f0_objetivo": f0_objetivo_de_programa(_campo(ciclo, "programa_json"))}


def leer_avisos_ticket(texto) -> tuple[float | None, list]:
    """D8-2.14: (sin_datos_s, avisos) de la columna `avisos_ticket` de un ciclo
    guardado. Vacía, ausente o dañada: (None, []) — el ticket se reimprime
    como antes, sin esas líneas. Nunca lanza."""
    if not isinstance(texto, str) or not texto.strip():
        return None, []
    try:
        datos = json.loads(texto)
    except (TypeError, ValueError):
        return None, []
    if not isinstance(datos, dict):
        return None, []
    sin_datos = datos.get("sin_datos_s")
    if isinstance(sin_datos, bool) or not isinstance(sin_datos, (int, float)):
        sin_datos = None
    avisos = datos.get("avisos")
    # X9 (D9-13.4): también avisos con clave + parámetros
    avisos = ([a for a in avisos if isinstance(a, str)
               or (isinstance(a, dict) and isinstance(a.get("clave"), str))]
              if isinstance(avisos, list) else [])
    return sin_datos, avisos


def _originales_del_ciclo(ciclo) -> dict:
    """{"serie_original", "modelo_original"} de un ciclo guardado por un equipo
    de automatización; {} si no los tiene (fabricación o ciclo histórico)."""
    so, mo = _campo(ciclo, "serie_original"), _campo(ciclo, "modelo_original")
    if (isinstance(so, str) and so.strip()) and (isinstance(mo, str) and mo.strip()):
        return {"serie_original": so, "modelo_original": mo}
    return {}


def format_ticket(ciclo, lecturas, p: Presentacion | None = None) -> str:
    """Arma el ticket completo de un ciclo guardado (reimpresión). `p`: la
    presentación a usar (el PDF de la UI pasa la suya); None = la vigente."""
    meta = {
        "numero_ciclo":          ciclo["numero_ciclo"],
        "serie":                 ciclo["serie"],
        "modelo":                ciclo["modelo"],
        **_originales_del_ciclo(ciclo),
        "version_sw":            ciclo["version_sw"],
        "nombre_ciclo":          ciclo["nombre_ciclo"],
        "tipo_ciclo":            ciclo["tipo_ciclo"],
        "temp_esterilizacion":   ciclo["temp_esterilizacion"],
        "tiempo_esterilizacion": ciclo["tiempo_esterilizacion"],
        "fecha_inicio":          ciclo["fecha_inicio"],
        "no_conforme":           ciclo_no_conforme(ciclo),   # P4 (D-14.4)
        **_meta_f0(ciclo),                                     # T29-07
    }
    # RCB-06.4: la carga guardada con el ciclo, con el modo de impresión que
    # regía al iniciar (no el actual del programa)
    carga = _campo(ciclo, "carga")
    if isinstance(carga, dict):
        meta["carga"] = carga
    # TIR-07: las columnas con que se imprimió (las guardadas al iniciar o,
    # en un ciclo viejo, la Principal y la presión de cámara)
    columnas = columnas_de_ciclo(ciclo)
    meta["columnas"] = columnas
    lecturas = list(lecturas or [])
    temp_final = temp_final_de(lecturas, columnas)

    p = p or presentacion_actual()       # una sola vez: todo el ticket igual
    # D8-2.14: las líneas de aviso del pie guardadas al cerrar el ciclo
    sin_datos_s, avisos = leer_avisos_ticket(_campo(ciclo, "avisos_ticket"))
    parts = [format_header(meta, p)]
    # ENT-06 (tanda 31): un ciclo con fecha_resultado imprimió en vivo las
    # líneas del resultado tras su primera fila «E» (las siguientes son de la
    # espera de la entrega); los ciclos anteriores quedan como antes
    extra = []
    if _campo(ciclo, "fecha_resultado"):
        extra = lineas_resultado(
            ciclo["resultado"],
            motivo_ticket(_campo(ciclo, "codigo_fallo"), _campo(ciclo, "motivo_fallo"), p),
            _f0_guardado(_campo(ciclo, "f0_final")), p,
            f0_exposicion=_f0_guardado(_campo(ciclo, "f0_exposicion")))
    filas_e = [i for i, r in enumerate(lecturas)
               if str(_campo(r, "fase_codigo") or "").strip() == "E"]
    despues_de = (filas_e[0] if filas_e else len(lecturas) - 1) if extra else None
    anterior = None
    for i, r in enumerate(lecturas):
        fase = _campo(r, "fase_codigo")
        # TIR-05: separador al cambiar de fase, con la misma regla que en vivo
        if cambio_de_fase(anterior, fase):
            parts.append(linea_separador_fase(columnas))
        anterior = str(fase or "")
        parts.append(format_row(r, p, columnas))
        if i == despues_de:
            parts += extra
    if extra and not lecturas:
        parts += extra
    parts.append(format_footer(
        ciclo["resultado"], ciclo["fecha_fin"],
        temp_final=temp_final, motivo=motivo_ticket(
            _campo(ciclo, "codigo_fallo"), _campo(ciclo, "motivo_fallo"), p),
        f0_total=_f0_guardado(_campo(ciclo, "f0_final")),
        f0_exposicion=_f0_guardado(_campo(ciclo, "f0_exposicion")),
        avisos=avisos or None,
        operador=_campo(ciclo, "operador") or None, p=p,
        sin_datos_s=sin_datos_s,
        alarmas=_campo(ciclo, "alarmas"),     # RAC-02
    ))
    return "\n".join(parts)
