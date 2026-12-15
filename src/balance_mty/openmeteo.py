"""Cliente de Open-Meteo para precipitación horaria (mm) en hora local de Monterrey.

Fuentes: archivo (reanálisis, observación reconstruida), pronóstico histórico (salidas archivadas de modelos de pronóstico)
y pronóstico en vivo. Cada respuesta se valida y conserva su celda de malla devuelta; no se reasigna nada en silencio.
Uso gratuito sin clave para fines no comerciales (límites públicos de la API); el uso comercial requiere plan de pago.
"""
from __future__ import annotations

import datetime as dt
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

TZ = "America/Monterrey"
ENDPOINTS = {
    "archivo": "https://archive-api.open-meteo.com/v1/archive",
    "pronostico_historico": "https://historical-forecast-api.open-meteo.com/v1/forecast",
    "pronostico": "https://api.open-meteo.com/v1/forecast",
}


class ClimaError(Exception):
    """Error base."""


class RedError(ClimaError):
    """Fallo de red o HTTP tras los reintentos."""


class RespuestaInvalida(ClimaError):
    """Respuesta mal formada, de otro huso o con unidades distintas de mm."""


@dataclass
class Serie:
    fuente: str
    lat_pedida: float
    lon_pedida: float
    lat_malla: float
    lon_malla: float
    elevacion: float | None
    horas: list[str]                       # ISO local, "2024-03-05T13:00"
    mm: list[float | None]
    obtenida_utc: str
    parcial: bool = False                  # hay nulos o faltan horas
    nulos: int = 0
    notas: list[str] = field(default_factory=list)
    servidor_utc: str | None = None        # cabecera Date del servidor, para detectar relojes locales desfasados
    utc_offset_s: int | None = None

    def por_hora(self) -> dict[str, float | None]:
        return dict(zip(self.horas, self.mm))


def build_url(fuente: str, lat: float, lon: float, start: dt.date | None = None, end: dt.date | None = None,
              forecast_hours: int | None = None, past_hours: int | None = None) -> str:
    q = {"latitude": f"{lat:.5f}", "longitude": f"{lon:.5f}", "hourly": "precipitation",
         "timezone": TZ, "precipitation_unit": "mm"}
    if start and end:
        q["start_date"], q["end_date"] = start.isoformat(), end.isoformat()
    if forecast_hours:
        q["forecast_hours"] = str(forecast_hours)
    if past_hours is not None:
        q["past_hours"] = str(past_hours)
    return ENDPOINTS[fuente] + "?" + urllib.parse.urlencode(q)


def _get(url: str, timeout: float, retries: int, backoff: float, opener=None) -> tuple[bytes, str | None]:
    opener = opener or urllib.request.urlopen
    last = None
    intentos = 0
    for i in range(retries + 1):
        intentos += 1
        try:
            with opener(url, timeout=timeout) as r:
                hdr = getattr(r, "headers", None)
                return r.read(), (hdr.get("Date") if hdr is not None else None)
        except urllib.error.HTTPError as e:
            last = e
            if e.code < 500 and e.code != 429:     # error del cliente: no tiene sentido reintentar
                break
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            last = e
        if i < retries:
            time.sleep(backoff * (2 ** i))
    raise RedError(f"Fallo de red tras {intentos} intento(s): {last}")


def parse_response(raw: bytes | str, fuente: str, lat: float, lon: float, ahora: dt.datetime | None = None) -> Serie:
    try:
        d = json.loads(raw)
    except (ValueError, TypeError) as e:
        raise RespuestaInvalida(f"JSON ilegible: {e}") from e
    if not isinstance(d, dict) or d.get("error"):
        raise RespuestaInvalida(f"La API devolvió un error: {d.get('reason') if isinstance(d, dict) else d}")
    h = d.get("hourly")
    if not h or "time" not in h or "precipitation" not in h:
        raise RespuestaInvalida("Falta hourly.time o hourly.precipitation")
    if d.get("hourly_units", {}).get("precipitation") != "mm":
        raise RespuestaInvalida(f"Unidad inesperada: {d.get('hourly_units')}")
    if d.get("timezone") != TZ:
        raise RespuestaInvalida(f"Huso inesperado: {d.get('timezone')}")
    t, p = h["time"], h["precipitation"]
    if len(t) != len(p) or not t:
        raise RespuestaInvalida("Longitudes distintas o serie vacía")
    nulos = sum(1 for v in p if v is None)
    notas = []
    if nulos:
        notas.append(f"{nulos} valores nulos")
    try:
        vals = [None if v is None else float(v) for v in p]
    except (TypeError, ValueError) as e:
        raise RespuestaInvalida(f"Valor de precipitación no numérico: {e}") from e
    if any(v is not None and (v < 0 or v != v) for v in vals):
        raise RespuestaInvalida("Precipitación negativa o no numérica")
    now = (ahora or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    try:
        lat_m, lon_m = float(d["latitude"]), float(d["longitude"])
    except (KeyError, TypeError, ValueError) as e:
        raise RespuestaInvalida(f"Falta o es inválida la celda de malla: {e}") from e
    return Serie(fuente, lat, lon, lat_m, lon_m, d.get("elevation"), list(t), vals,
                 now.isoformat(timespec="seconds"), parcial=bool(nulos), nulos=nulos, notas=notas)


def fetch(fuente: str, lat: float, lon: float, start: dt.date | None = None, end: dt.date | None = None,
          forecast_hours: int | None = None, past_hours: int | None = None, timeout: float = 15.0, retries: int = 2,
          backoff: float = 1.0, opener=None, ahora: dt.datetime | None = None) -> Serie:
    url = build_url(fuente, lat, lon, start, end, forecast_hours, past_hours)
    body, date_hdr = _get(url, timeout, retries, backoff, opener)
    s = parse_response(body, fuente, lat, lon, ahora)
    if date_hdr:
        try:
            from email.utils import parsedate_to_datetime
            s.servidor_utc = parsedate_to_datetime(date_hdr).astimezone(dt.timezone.utc).isoformat(timespec="seconds")
        except (TypeError, ValueError):
            s.notas.append("cabecera Date ilegible")
    try:
        s.utc_offset_s = int(json.loads(body).get("utc_offset_seconds"))
    except (TypeError, ValueError):
        pass
    if start and end:
        esperadas = ((end - start).days + 1) * 24
        if len(s.horas) != esperadas:
            s.parcial = True
            s.notas.append(f"se esperaban {esperadas} horas y llegaron {len(s.horas)}")
    return s


def esta_caducada(s: Serie, max_edad_min: float, ahora: dt.datetime | None = None) -> bool:
    now = (ahora or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    return (now - dt.datetime.fromisoformat(s.obtenida_utc)).total_seconds() > max_edad_min * 60
