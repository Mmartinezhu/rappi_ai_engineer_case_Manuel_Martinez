"""Proveedor de respaldo del pronóstico: MET Norway (api.met.no, Locationforecast 2.0, versión compact).

Se usa solo cuando Open-Meteo falla en una zona. No pide clave; exige un User-Agent que identifique la aplicación
(configurable con METNO_USER_AGENT). Devuelve la misma Serie que el cliente de Open-Meteo, con la misma convención:
el valor de la hora local H es la lluvia acumulada entre H-1 y H. En MET Norway el bloque next_1_hours de la marca T
cubre de T a T+1, así que se etiqueta con T+1. Monterrey usa UTC-6 todo el año.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import ssl
import urllib.parse
import urllib.request

from . import openmeteo as OM

URL = "https://api.met.no/weatherapi/locationforecast/2.0/compact"
UA_POR_DEFECTO = "balance-monterrey/1.0 (motor de alertas de saturacion)"
TZ_OFFSET = dt.timedelta(hours=-6)
FUENTE = "met-norway"


def _opener_con_certificados():
    """Usa el almacén de certifi si está disponible: en Windows el almacén del sistema no siempre trae la cadena de api.met.no."""
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        ctx = ssl.create_default_context()
    ua = os.environ.get("METNO_USER_AGENT") or UA_POR_DEFECTO

    def abrir(url, timeout):
        return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": ua}), timeout=timeout, context=ctx)
    return abrir


def build_url(lat: float, lon: float) -> str:
    return URL + "?" + urllib.parse.urlencode({"lat": f"{lat:.4f}", "lon": f"{lon:.4f}"})   # la API acepta 4 decimales


def parse_response(raw, lat: float, lon: float, base_local: dt.datetime, horas: int, ahora: dt.datetime | None = None) -> OM.Serie:
    """base_local: hora local de Monterrey (naive, en punto) con la que debe empezar la serie, como en Open-Meteo con past_hours=0."""
    try:
        d = json.loads(raw)
        props = d["properties"]
        unidad = props["meta"]["units"].get("precipitation_amount")
        ts = props["timeseries"]
        lon_m, lat_m = float(d["geometry"]["coordinates"][0]), float(d["geometry"]["coordinates"][1])
    except (ValueError, TypeError, KeyError, IndexError, AttributeError) as e:
        raise OM.RespuestaInvalida(f"MET Norway: respuesta mal formada: {e}") from e
    if unidad != "mm":
        raise OM.RespuestaInvalida(f"MET Norway: unidad inesperada {unidad!r}")
    if not isinstance(ts, list) or not ts:
        raise OM.RespuestaInvalida("MET Norway: serie vacía")
    por_hora: dict[str, float] = {}
    for t in ts:
        try:
            inicio = dt.datetime.fromisoformat(str(t["time"]).replace("Z", "+00:00"))
            det = (t.get("data") or {}).get("next_1_hours")
        except (TypeError, ValueError, KeyError, AttributeError) as e:
            raise OM.RespuestaInvalida(f"MET Norway: marca de tiempo inválida: {e}") from e
        if not det:
            continue                                        # más allá de unas 60 h solo hay bloques de 6 h
        try:
            v = float(det["details"]["precipitation_amount"])
        except (TypeError, ValueError, KeyError) as e:
            raise OM.RespuestaInvalida(f"MET Norway: precipitación no numérica: {e}") from e
        if v < 0 or v != v:
            raise OM.RespuestaInvalida("MET Norway: precipitación negativa o no numérica")
        if inicio.tzinfo is None:
            raise OM.RespuestaInvalida("MET Norway: marca de tiempo sin zona")
        etiqueta = (inicio.astimezone(dt.timezone.utc) + TZ_OFFSET).replace(tzinfo=None) + dt.timedelta(hours=1)
        por_hora[etiqueta.strftime("%Y-%m-%dT%H:00")] = v
    claves = [(base_local + dt.timedelta(hours=i)).strftime("%Y-%m-%dT%H:00") for i in range(horas)]
    vals = [por_hora.get(k) for k in claves]
    faltan = sum(v is None for v in vals[1:])               # la hora base ya pasó en parte y MET puede no traerla; no se usa como horizonte
    if all(v is None for v in vals[1:]):
        raise OM.RespuestaInvalida("MET Norway: no cubre las horas pedidas")
    now = (ahora or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    notas = ["respaldo MET Norway"] + ([f"{faltan} horas sin dato"] if faltan else [])
    return OM.Serie(FUENTE, lat, lon, lat_m, lon_m, None, claves, vals, now.isoformat(timespec="seconds"),
                    parcial=bool(faltan), nulos=faltan, notas=notas, utc_offset_s=-6 * 3600)


def fetch(lat: float, lon: float, horas: int, base_local: dt.datetime, timeout: float = 15.0, retries: int = 1,
          backoff: float = 1.0, opener=None, ahora: dt.datetime | None = None) -> OM.Serie:
    body, date_hdr = OM._get(build_url(lat, lon), timeout, retries, backoff, opener or _opener_con_certificados())
    s = parse_response(body, lat, lon, base_local, horas, ahora)
    if date_hdr:
        try:
            from email.utils import parsedate_to_datetime
            s.servidor_utc = parsedate_to_datetime(date_hdr).astimezone(dt.timezone.utc).isoformat(timespec="seconds")
        except (TypeError, ValueError):
            s.notas.append("cabecera Date ilegible")
    return s


def con_respaldo(principal=OM.fetch, respaldo=fetch):
    """Devuelve un fetcher con la firma de Open-Meteo que, si Open-Meteo falla en una zona, consulta MET Norway.
    Si ambos fallan levanta ClimaError con los dos motivos, y la zona baja a la alerta por horario."""
    def fetcher(fuente, lat, lon, forecast_hours=None, past_hours=None, ahora=None, **kw):
        try:
            return principal(fuente, lat, lon, forecast_hours=forecast_hours, past_hours=past_hours, ahora=ahora, **kw)
        except OM.ClimaError as e1:
            ref = (ahora or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
            base = (ref + TZ_OFFSET).replace(tzinfo=None, minute=0, second=0, microsecond=0)
            try:
                s = respaldo(lat, lon, forecast_hours or 4, base, ahora=ahora)
            except OM.ClimaError as e2:
                raise OM.ClimaError(f"Open-Meteo: {e1}; MET Norway: {e2}") from e2
            s.notas.insert(0, f"Open-Meteo falló ({type(e1).__name__}); se usó MET Norway")
            return s
    return fetcher
