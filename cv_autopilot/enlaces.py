"""Normaliza los enlaces de contacto (LinkedIn) para pintarlos en CV y carta.

Hay slugs con tilde (/in/josé-garcía). LinkedIn los sirve percent-encoded
(/in/jos%C3%A9-garc%C3%ADa) y, sin la tilde, pueden ser OTRA persona: por eso
nunca se quita el acento, solo se codifica en el href.

- linkedin_url(): href absoluto y percent-encoded (https://www.linkedin.com/in/x/),
  que funciona igual en el visor de PDF, en un ATS o pegado en un formulario.
- linkedin_texto(): lo que se ve, legible y con la tilde (linkedin.com/in/x).
Aceptan cualquier forma: slug suelto, linkedin.com/in/x, URL completa,
con o sin %-encoding y con o sin barra final.
"""
from __future__ import annotations

import re
from urllib.parse import quote, unquote

_PREFIJO = re.compile(r"^(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/(?:in/)?", re.I)


def _slug(valor) -> str:
    v = unquote(str(valor or "").strip())
    v = _PREFIJO.sub("", v)
    v = v.split("?", 1)[0].split("#", 1)[0].strip("/ ")
    return v


def linkedin_url(valor) -> str:
    slug = _slug(valor)
    if not slug:
        return ""
    return "https://www.linkedin.com/in/" + quote(slug, safe="-_.~") + "/"


def linkedin_texto(valor) -> str:
    slug = _slug(valor)
    return f"linkedin.com/in/{slug}" if slug else ""
