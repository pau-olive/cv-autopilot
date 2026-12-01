"""Capa de IA con tres motores intercambiables (variable CV_AI_BACKEND).

  * ``openai``: cualquier API compatible con OpenAI Chat Completions (OpenAI,
    Groq, OpenRouter, Together, Ollama, LM Studio...). Se configura con
    CV_AI_BASE_URL, CV_AI_API_KEY, CV_AI_MODEL y, opcionalmente,
    CV_AI_MODEL_FAST para las tareas ligeras (puntuar ofertas).
  * ``router``: un módulo Python propio con ``ask(prompt, profile, system)``
    que devuelva ``(texto, meta)``; se carga desde CV_AI_ROUTER_DIR. Sirve para
    enchufar un enrutador multi-proveedor con su propia gestión de claves.
  * ``demo``: sin red ni claves. El análisis de ofertas y la selección del CV
    los hace un motor heurístico local (``demo_ia.py``) para poder ver el
    proyecto funcionando de punta a punta.

``auto`` (por defecto) elige ``router`` si hay CV_AI_ROUTER_DIR, ``openai`` si
hay CV_AI_API_KEY o CV_AI_BASE_URL, y ``demo`` en otro caso.

Las claves nunca viven en el código: solo en variables de entorno o en `.env`.
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from .config import env, log


class ModoDemo(RuntimeError):
    """Se lanza cuando una función necesita un modelo de verdad y estamos en demo."""


def backend() -> str:
    b = env("CV_AI_BACKEND", "auto").lower()
    if b != "auto":
        return b
    if env("CV_AI_ROUTER_DIR"):
        return "router"
    if env("CV_AI_API_KEY") or env("CV_AI_BASE_URL"):
        return "openai"
    return "demo"


def es_demo() -> bool:
    return backend() == "demo"


def descripcion() -> str:
    b = backend()
    if b == "openai":
        return f"openai-compatible ({env('CV_AI_MODEL', 'gpt-4o-mini')} en {_base_url()})"
    if b == "router":
        return f"router propio ({env('CV_AI_ROUTER_DIR')})"
    return "demo (motor heurístico local, sin IA)"


# --------------------------------------------------------------------------- #
# Motores
# --------------------------------------------------------------------------- #
def _base_url() -> str:
    return (env("CV_AI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")


def _openai(prompt: str, perfil: str, system: str | None) -> str:
    modelo = env("CV_AI_MODEL", "gpt-4o-mini")
    if perfil == "fast" and env("CV_AI_MODEL_FAST"):
        modelo = env("CV_AI_MODEL_FAST")
    mensajes = ([{"role": "system", "content": system}] if system else []) + [
        {"role": "user", "content": prompt}]
    cuerpo = json.dumps({"model": modelo, "messages": mensajes,
                         "temperature": 0.2}).encode("utf-8")
    cabeceras = {"Content-Type": "application/json"}
    if env("CV_AI_API_KEY"):
        cabeceras["Authorization"] = f"Bearer {env('CV_AI_API_KEY')}"
    req = urllib.request.Request(f"{_base_url()}/chat/completions", data=cuerpo,
                                 headers=cabeceras, method="POST")
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=int(env("CV_AI_TIMEOUT", "180"))) as r:
            d = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"La API de IA respondió {e.code}: "
                           f"{e.read().decode('utf-8', 'replace')[:300]}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise RuntimeError(f"No se pudo llamar a la API de IA: {e}") from e
    log(f"IA: {modelo} ({time.time() - t0:.1f}s)")
    return d["choices"][0]["message"]["content"] or ""


_ROUTER = None


def _router(prompt: str, perfil: str, system: str | None) -> str:
    global _ROUTER
    if _ROUTER is None:
        ruta = str(Path(env("CV_AI_ROUTER_DIR")).expanduser())
        if ruta not in sys.path:
            sys.path.insert(0, ruta)
        try:
            import router as _r  # type: ignore
        except ImportError as e:
            raise RuntimeError(f"No se pudo importar router.py desde {ruta}: {e}") from e
        _ROUTER = _r
    texto, meta = _ROUTER.ask(prompt, profile=perfil, system=system)
    log(f"IA: {meta.get('provider')}/{meta.get('model')} ({meta.get('seconds')}s)")
    return texto


def preguntar(prompt: str, perfil: str = "smart", system: str | None = None) -> str:
    """Llama al motor configurado y devuelve el texto. Lanza RuntimeError si falla."""
    b = backend()
    if b == "openai":
        return _openai(prompt, perfil, system)
    if b == "router":
        return _router(prompt, perfil, system)
    raise ModoDemo(
        "Esta función necesita un modelo de IA y el proyecto está en modo demo. "
        "Configura CV_AI_API_KEY (y CV_AI_BASE_URL / CV_AI_MODEL) en .env."
    )


_JSON_FENCE = re.compile(r"```(?:json)?\s*(.+?)\s*```", re.S)


def _extraer_json(texto: str) -> str:
    """Los modelos envuelven a menudo el JSON en ```json ... ``` o lo rodean de prosa."""
    m = _JSON_FENCE.search(texto)
    if m:
        return m.group(1)
    ini = min([i for i in (texto.find("{"), texto.find("[")) if i != -1], default=-1)
    if ini == -1:
        return texto
    fin = max(texto.rfind("}"), texto.rfind("]"))
    return texto[ini:fin + 1] if fin > ini else texto[ini:]


def preguntar_json(prompt: str, perfil: str = "smart",
                   system: str | None = None, intentos: int = 3) -> dict | list:
    """Igual que preguntar() pero exige JSON válido, reintentando si el modelo se desvía."""
    sistema = (system or "") + (
        "\n\nDevuelve EXCLUSIVAMENTE un objeto JSON válido, sin texto antes ni después, "
        "sin comentarios y sin bloques de código markdown."
    )
    ultimo = ""
    for n in range(1, intentos + 1):
        bruto = preguntar(prompt, perfil=perfil, system=sistema.strip())
        ultimo = bruto
        try:
            return json.loads(_extraer_json(bruto))
        except json.JSONDecodeError as e:
            log(f"JSON inválido (intento {n}/{intentos}): {e}")
            prompt = (
                prompt
                + "\n\nTu respuesta anterior NO era JSON válido ("
                + str(e)
                + "). Devuelve solo el JSON."
            )
    raise RuntimeError(
        "El modelo no devolvió JSON válido tras "
        f"{intentos} intentos. Última respuesta:\n{ultimo[:800]}"
    )
