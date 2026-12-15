"""Envío a Telegram. Desactivado por defecto: solo envía con activado=True y credenciales en variables de entorno.

Variables: TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID. El token nunca se imprime ni se guarda en errores o registros.
"""
from __future__ import annotations

import json
import errno
import os
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request


class TelegramError(Exception):
    """incierto=True: la solicitud pudo haber llegado a Telegram (tiempo agotado, respuesta ilegible, error 5xx).
    incierto=False: el rechazo es explícito o la solicitud nunca salió."""

    def __init__(self, mensaje: str, incierto: bool = False):
        super().__init__(mensaje)
        self.incierto = incierto


def _limpiar(msg: str, token: str | None) -> str:
    return msg.replace(token, "***") if token else msg


_ERRNO_SIN_ENVIO = {errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN, errno.ECONNREFUSED, errno.EADDRNOTAVAIL}


def _pudo_llegar(e: BaseException) -> bool:
    """Un rechazo HTTP 4xx o una conexión que nunca se abrió no pudieron entregar el mensaje; lo demás sí pudo."""
    if isinstance(e, urllib.error.HTTPError):
        return e.code >= 500
    if isinstance(e, urllib.error.URLError):
        r = e.reason
        if isinstance(r, (ConnectionRefusedError, socket.gaierror, ssl.SSLCertVerificationError)):
            return False                                                 # la solicitud nunca salió
        if isinstance(r, OSError) and getattr(r, "errno", None) in _ERRNO_SIN_ENVIO:
            return False                                                 # red o host inalcanzable antes de transmitir
        return True
    return True


def _describir(e: BaseException) -> str:
    """Solo la clase del fallo y el estado HTTP: el texto de la excepción puede traer la URL con el token codificado."""
    codigo = getattr(e, "code", None)
    return f"{type(e).__name__}" + (f" (HTTP {codigo})" if isinstance(codigo, int) else "")


def enviar(texto: str, activado: bool = False, token: str | None = None, chat_id: str | None = None,
           opener=None, timeout: float = 10.0) -> dict:
    if not activado:
        return {"estado": "desactivado", "motivo": "el envío está desactivado por defecto"}
    token = token or os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = chat_id or os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        raise TelegramError("faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID")
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": texto}).encode()
    try:
        with (opener or urllib.request.urlopen)(urllib.request.Request(url, data=data, method="POST"), timeout=timeout) as r:
            estado_http = getattr(r, "status", 200)
            if isinstance(estado_http, int) and estado_http >= 400:
                raise TelegramError(f"HTTP {estado_http}", incierto=estado_http >= 500)
            d = json.loads(r.read())
    except TelegramError:
        raise
    except Exception as e:                            # noqa: BLE001  cualquier fallo de red o de protocolo, sin su texto, que puede traer el token
        raise TelegramError(_describir(e), incierto=_pudo_llegar(e)) from None
    if not isinstance(d, dict):
        raise TelegramError("respuesta inválida", incierto=True)
    if d.get("ok") is not True:                       # solo el booleano JSON true confirma el envío
        code = d.get("error_code")                       # la descripción del servidor puede repetir la URL con el token: no se copia
        raise TelegramError("respuesta no exitosa" + (f" (código {code})" if isinstance(code, int) else ""),
                            incierto=d.get("ok") is not False)
    resultado = d.get("result")
    mid = resultado.get("message_id") if isinstance(resultado, dict) else None
    if not isinstance(mid, int) or isinstance(mid, bool):                         # nunca se imprime texto que venga del servidor
        raise TelegramError("respuesta inválida", incierto=True)
    return {"estado": "enviado", "message_id": mid}


def main(argv=None, opener=None) -> int:
    """Uso: python -m balance_mty.telegram --texto "mensaje" [--activar]

    Sin --activar no se contacta a Telegram. Con --activar se necesitan TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID y la
    autorización explícita de quien responde por la operación."""
    import argparse
    import sys
    ap = argparse.ArgumentParser(description="Prueba de envío a Telegram (desactivada por defecto)")
    ap.add_argument("--texto", required=True)
    ap.add_argument("--activar", action="store_true")
    a = ap.parse_args(argv)
    try:
        r = enviar(a.texto, activado=a.activar, opener=opener)
    except TelegramError as e:
        print(f"Error de envío: {e}", file=sys.stderr)
        return 2
    print(json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
