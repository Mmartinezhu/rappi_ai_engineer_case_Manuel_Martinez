"""Agente redactor: el motor fija cifras y acciones; el modelo solo redacta; un validador comprueba los datos.

Si el texto del modelo cambia un dato o la generación falla, se usa una plantilla determinista.
El modelo se llama únicamente si hay clave de API en la variable ANTHROPIC_API_KEY y se pide de forma explícita.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import urllib.request
from dataclasses import dataclass, field

MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
MAX_PALABRAS = 40                     # lectura en diez segundos a unas cuatro palabras por segundo
MAX_ZONAS_SECUNDARIAS = 3
MODELO_POR_DEFECTO = "claude-haiku-5-5"


_NIVEL_TEXTO = {"bajo": "baja", "moderado": "media", "alto": "alta", "critico": "crítica"}


def nivel_texto(nivel: str) -> str:
    """Nombre del nivel tal como lo lee el operador: concuerda con 'alerta' (femenino), 'moderado' se lee 'media' como pide el caso y 'critico' lleva tilde. Los identificadores internos no cambian."""
    return _NIVEL_TEXTO.get(nivel, nivel)


def mxn(x: float) -> str:
    return "$" + f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def num(x: float, d: int = 1) -> str:
    return f"{x:.{d}f}".replace(".", ",")


@dataclass
class Hechos:
    zona: str
    nivel: str
    fecha: str                        # AAAA-MM-DD de la hora objetivo
    hora: int
    hora_accion: str                  # "AAAA-MM-DD HH:MM"
    pago_base: float | None
    pago_objetivo: float | None
    antecedente: dict | None          # {"fecha", "hora", "ratio", "pago"}
    zonas_secundarias: list = field(default_factory=list)
    revision_humana: bool = False
    catalogo_zonas: list = field(default_factory=list)
    pago_sugerido: bool = False       # R2: muestra el pago objetivo como sugerencia sujeta a revisión humana, no oculto

    def texto_hora(self) -> str:
        return f"{self.hora:02d}:00"

    def texto_accion(self) -> str:
        return self.hora_accion[11:16]

    def texto_antecedente(self) -> str | None:
        a = self.antecedente
        if not a:
            return None
        d = dt.date.fromisoformat(a["fecha"])
        return f"{d.day} {MESES[d.month - 1]}, {a['hora']} h, ratio {num(a['ratio'])}"

    def canonico(self) -> str:
        """Todas las cadenas con datos que el texto puede contener; sirve para validar."""
        partes = [self.zona, self.nivel, self.texto_hora(), self.texto_accion(), self.texto_antecedente() or ""]
        if self.pago_base is not None:
            partes.append(mxn(self.pago_base))
        if self.pago_objetivo is not None:
            partes.append(mxn(self.pago_objetivo))
        partes += self.zonas_secundarias[:MAX_ZONAS_SECUNDARIAS]
        return " ".join(partes)


def hechos_desde_alerta(a: dict, antecedente: dict | None, catalogo: list[str]) -> Hechos:
    return Hechos(zona=a["zona"], nivel=a["nivel"], fecha=a["fecha"], hora=a["hora"], hora_accion=a["hora_accion"],
                  pago_base=a.get("pago_base"), pago_objetivo=a.get("pago_objetivo"), antecedente=antecedente,
                  zonas_secundarias=[z["zona"] for z in a.get("zonas_cercanas", [])][:MAX_ZONAS_SECUNDARIAS],
                  revision_humana=bool(a.get("revision_humana")), catalogo_zonas=catalogo,
                  pago_sugerido="reglas-v2:R2" in a.get("reglas_activas", []))


def buscar_antecedente(train, zona: str, bloque: str, grupo: str, block_of, rain_group, antes_de: dt.date | None = None) -> dict | None:
    """Última hora saturada comparable de la misma zona, bloque y grupo de lluvia; si no hay, cualquier lluvia del bloque."""
    for exigir_grupo in (True, False):
        c = [r for r in train if r.zone == zona and r.saturated and block_of(r.hour) == bloque
             and (not exigir_grupo or rain_group(r.rain) == grupo) and (antes_de is None or r.date < antes_de)]
        if c:
            r = max(c, key=lambda x: (x.date, x.hour))
            return {"fecha": r.date.isoformat(), "hora": r.hour, "ratio": r.orders / r.conn, "pago": r.earn,
                    "mismo_grupo_de_lluvia": exigir_grupo}
    return None


def plantilla(h: Hechos) -> str:
    r = oraciones(h)
    return " ".join(v[0] for v in r.values())


def _plantilla_antigua(h: Hechos) -> str:
    z = h.zonas_secundarias[:MAX_ZONAS_SECUNDARIAS]
    t = f"Alerta {nivel_texto(h.nivel)} en {h.zona}: saturación probable a las {h.texto_hora()}."
    ant = h.texto_antecedente()
    t += f" Antecedente: {ant}." if ant else " Sin antecedente comparable."
    if h.pago_objetivo is not None and h.pago_base is not None and not h.revision_humana:
        t += f" Subir pago de {mxn(h.pago_base)} a {mxn(h.pago_objetivo)} MXN antes de las {h.texto_accion()}."
    else:
        t += f" Pago objetivo no fijado: revisión humana antes de las {h.texto_accion()}."
    if z:
        t += " Vigilar: " + ", ".join(z) + "."
    return t


def oraciones(h: Hechos) -> dict[str, list[str]]:
    """Gramática cerrada: cada ranura admite unas pocas redacciones equivalentes construidas solo con los datos del motor."""
    ranuras = {"alerta": [f"Alerta {nivel_texto(h.nivel)} en {h.zona}: saturación probable a las {h.texto_hora()}.",
                          f"Alerta {nivel_texto(h.nivel)} en {h.zona}: se prevé saturación a las {h.texto_hora()}.",
                          f"A las {h.texto_hora()} se prevé saturación en {h.zona}: alerta {nivel_texto(h.nivel)}."]}
    if h.pago_objetivo is not None and h.pago_base is not None and not h.revision_humana:
        ranuras["pago"] = [f"Subir pago de {mxn(h.pago_base)} a {mxn(h.pago_objetivo)} MXN antes de las {h.texto_accion()}."]
    elif h.pago_sugerido and h.pago_objetivo is not None and h.pago_base is not None:
        ranuras["pago"] = [f"Pago sugerido de {mxn(h.pago_base)} a {mxn(h.pago_objetivo)} MXN, sujeto a revisión humana antes de las {h.texto_accion()}."]
    else:
        ranuras["pago"] = [f"Pago objetivo no fijado: revisión humana antes de las {h.texto_accion()}.",
                           f"Revisión humana antes de las {h.texto_accion()}: pago objetivo no fijado."]
    if h.zonas_secundarias:
        ranuras["vigilancia"] = ["Vigilar: " + ", ".join(h.zonas_secundarias[:MAX_ZONAS_SECUNDARIAS]) + "."]
    ant = h.texto_antecedente()                       # el operador no lo revisa: sirve para comparar después, así que va al final
    ranuras["antecedente"] = [f"Antecedente: {ant}."] if ant else ["Sin antecedente comparable."]
    # _partir compara el texto con los espacios normalizados, así que las redacciones también lo están (nombres con espacios dobles)
    return {k: [" ".join(v.split()) for v in vs] for k, vs in ranuras.items()}


def _partir(texto: str, ranuras: dict[str, list[str]]) -> dict[str, str] | None:
    """Consume el texto con una redacción de cada ranura, en cualquier orden; None si sobra o falta algo."""
    resto, usadas = " ".join(texto.split()), {}
    pendientes = set(ranuras)
    while pendientes:
        for r in sorted(pendientes):
            hit = next((v for v in ranuras[r] if resto == v or resto.startswith(v + " ")), None)
            if hit:
                usadas[r] = hit
                resto = resto[len(hit):].lstrip()
                pendientes.discard(r)
                break
        else:
            return None
    return usadas if not resto else None


def validar(texto: str, h: Hechos) -> list[str]:
    """El texto debe ser exactamente una redacción permitida de cada oración, con los datos del motor y sin nada más.

    Es una decisión de diseño estricta (D16): se pierde libertad de estilo a cambio de que ninguna negación, cifra,
    zona o instrucción ajena a los datos pueda pasar."""
    ranuras = oraciones(h)
    errs = []
    if _partir(texto, ranuras) is None:
        errs.append("el texto no coincide con ninguna redacción permitida de las oraciones de la alerta")
        low = texto.lower()
        # pistas para el registro; la decisión de rechazo ya está tomada
        if h.zona not in texto:
            errs.append("falta la zona")
        if nivel_texto(h.nivel).lower() not in low:
            errs.append("falta el nivel")
        if h.texto_hora() not in texto:
            errs.append("falta la hora objetivo")
        if h.texto_accion() not in texto:
            errs.append("falta el plazo de acción")
        if h.texto_antecedente() and h.texto_antecedente() not in texto:
            errs.append("falta o cambió el antecedente comparable")
        for z in h.zonas_secundarias[:MAX_ZONAS_SECUNDARIAS]:
            if z not in texto:
                errs.append(f"falta la zona secundaria {z}")
    # el tope de lectura limita lo que escribe un modelo; la plantilla determinista es el respaldo y siempre es válida,
    # aunque un nombre de zona largo la alargue (redactar lo marca en lectura_larga)
    if len(texto.split()) > MAX_PALABRAS and texto != plantilla(h):
        errs.append(f"excede {MAX_PALABRAS} palabras ({len(texto.split())})")
    return errs


def prompt_para_modelo(h: Hechos) -> tuple[str, str]:
    sistema = ("Redactas alertas operativas en español para un operador que las lee en diez segundos. "
               f"Usa como máximo {MAX_PALABRAS} palabras. Para cada oración elige UNA de las redacciones permitidas, cópiala sin cambiar "
               "ningún carácter y une las oraciones con un espacio. Pon primero la alerta, luego el pago, luego la vigilancia y al final el antecedente. No agregues nada más. "
               "Responde solo con el texto de la alerta.")
    return sistema, json.dumps({k: v for k, v in oraciones(h).items()}, ensure_ascii=False)


def generar_con_modelo(h: Hechos, api_key: str, modelo: str = MODELO_POR_DEFECTO, opener=None, timeout: float = 20.0) -> str:
    """Llama a la API de mensajes de Anthropic. Envía solo los datos de la alerta (sin datos personales)."""
    sistema, usuario = prompt_para_modelo(h)
    # sin razonamiento extendido: el texto es corto y los tokens de razonamiento se cobrarían como salida
    body = json.dumps({"model": modelo, "max_tokens": 300, "thinking": {"type": "disabled"}, "system": sistema,
                       "messages": [{"role": "user", "content": usuario}]}).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, method="POST",
                                 headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with (opener or urllib.request.urlopen)(req, timeout=timeout) as r:
        d = json.loads(r.read())
    return "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text")


class _NoRedirigir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None                                   # urllib convierte la redirección en HTTPError


_SIN_REDIRECCIONES = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirigir)   # sin proxies del entorno
MODELO_LOCAL_POR_DEFECTO = "qwen2.5:3b"
HOSTS_LOCALES = ("127.0.0.1", "localhost", "[::1]")


def generar_con_ollama(h: Hechos, modelo: str = MODELO_LOCAL_POR_DEFECTO, host: str = "http://127.0.0.1:11434",
                       opener=None, timeout: float = 300.0) -> str:
    """Redacta con un modelo local servido por Ollama. Solo acepta direcciones de este equipo: ningún dato sale de él."""
    from urllib.parse import urlparse
    if urlparse(host).hostname not in {x.strip("[]") for x in HOSTS_LOCALES}:
        raise ValueError("el modelo local solo puede estar en este equipo (127.0.0.1 o localhost)")
    sistema, usuario = prompt_para_modelo(h)
    body = json.dumps({"model": modelo, "stream": False, "options": {"temperature": 0.2, "num_predict": 200},
                       "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}]}).encode()
    req = urllib.request.Request(host.rstrip("/") + "/api/chat", data=body, method="POST", headers={"content-type": "application/json"})
    with (opener or _SIN_REDIRECCIONES.open)(req, timeout=timeout) as r:        # una redirección enviaría el texto fuera del equipo
        d = json.loads(r.read())
    contenido = d.get("message", {}).get("content") if isinstance(d.get("message"), dict) else None
    if not isinstance(contenido, str):
        raise TypeError("el modelo local no devolvió texto")                        # redactar() cae a la plantilla
    return contenido


def redactar(h: Hechos, generador=None) -> dict:
    """generador: callable(Hechos) -> str, o None para usar solo la plantilla."""
    base = plantilla(h)
    out = {"texto": base, "origen": "plantilla", "errores_validacion": [], "motivo_respaldo": None, "palabras": len(base.split()),
           "lectura_larga": len(base.split()) > MAX_PALABRAS}
    if generador is None:
        out["motivo_respaldo"] = "modelo no solicitado"
        return out
    try:
        t = generador(h)
    except Exception as e:                                                     # noqa: BLE001  cualquier fallo cae a la plantilla
        out["motivo_respaldo"] = f"falló la generación: {type(e).__name__}"
        return out
    errs = validar(t, h)                                                       # el tope se comprueba sobre lo que envió el modelo, sin normalizar
    if not errs:
        t = " ".join(t.split())
    if errs:
        out["errores_validacion"], out["motivo_respaldo"] = errs, "el texto del modelo no pasó la validación"
        out["texto_rechazado"] = t
        return out
    out.update({"texto": t, "origen": "modelo", "palabras": len(t.split()), "lectura_larga": len(t.split()) > MAX_PALABRAS})
    return out
