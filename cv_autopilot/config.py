"""Rutas, constantes y utilidades compartidas (notificaciones, logging).

Todo lo que depende de la máquina se configura con variables de entorno (ver
`.env.example`). Sin ninguna variable, el proyecto arranca en MODO DEMO con el
CV ficticio de `ejemplo/` y sin llamar a ningún servicio externo.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

# --------------------------------------------------------------------------- #
# .env opcional (sin dependencias: KEY=valor por línea)
# --------------------------------------------------------------------------- #
RAIZ = Path(__file__).resolve().parent.parent


def _cargar_env(ruta: Path) -> None:
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, _, valor = linea.partition("=")
        clave, valor = clave.strip(), valor.strip().strip('"').strip("'")
        if clave and clave not in os.environ:   # el entorno real manda
            os.environ[clave] = valor


_cargar_env(RAIZ / ".env")


def env(nombre: str, defecto: str = "") -> str:
    return os.environ.get(nombre, defecto).strip()


# --------------------------------------------------------------------------- #
# Rutas del proyecto
# --------------------------------------------------------------------------- #
DATA = Path(os.path.expanduser(env("CV_DATA_DIR") or str(RAIZ / "data")))
EJEMPLO = RAIZ / "ejemplo"        # CV ficticio, traducciones y ofertas de demo
ORIGEN = DATA / "origen"          # CVs fuente (PDF/DOCX) para `cv import`
SALIDAS = DATA / "salidas"        # PDFs generados por candidatura
OFERTAS = DATA / "ofertas"        # textos de ofertas guardados
CV_BASE = DATA / "cv_base.yaml"   # verdad única: los datos reales del candidato
DB = DATA / "applications.db"
PLANTILLAS = Path(__file__).resolve().parent / "templates"

for d in (DATA, ORIGEN, SALIDAS, OFERTAS):
    d.mkdir(parents=True, exist_ok=True)

# Primer arranque: si no hay CV base, se parte del CV ficticio de ejemplo para
# que todo funcione nada más clonar. Después se edita data/cv_base.yaml.
for _nombre in ("cv_base.yaml", "traducciones.yaml"):
    if not (DATA / _nombre).exists() and (EJEMPLO / _nombre).exists():
        shutil.copy(EJEMPLO / _nombre, DATA / _nombre)

# --------------------------------------------------------------------------- #
# Integraciones opcionales
# --------------------------------------------------------------------------- #
# Avisos: cualquier comando que reciba el mensaje como último argumento
# (un script de Telegram, ntfy, notify-send...). Vacío = no se avisa.
NOTIFY_CMD = env("CV_NOTIFY_CMD")

# Correo: CLI `gog` (Gmail desde la terminal). Vacío = sin envío ni inbox.
CUENTA_EMAIL = env("CV_EMAIL_CUENTA")
GOG = env("CV_GOG_BIN", "gog")

# URL pública de la web, solo para mostrarla en mensajes de la CLI.
WEB_URL = env("CV_WEB_URL", "http://127.0.0.1:8000")


def log(msg: str) -> None:
    print(f"[cv] {msg}", file=sys.stderr)


def notificar(msg: str) -> bool:
    """Manda un aviso con el comando de CV_NOTIFY_CMD, si está configurado."""
    if not NOTIFY_CMD:
        return False
    try:
        r = subprocess.run(
            [*shlex.split(NOTIFY_CMD), msg], capture_output=True, text=True, timeout=30
        )
        if r.returncode != 0:
            log(f"el comando de aviso falló: {r.stderr.strip()[:200]}")
            return False
        return True
    except (OSError, subprocess.SubprocessError) as e:
        log(f"no se pudo notificar: {e}")
        return False


def slug(texto: str, maxlen: int = 40) -> str:
    """Convierte 'Acme Corp, S.L.' en 'acme-corp-sl' para nombres de fichero."""
    import re
    import unicodedata

    t = unicodedata.normalize("NFKD", texto or "")
    t = t.encode("ascii", "ignore").decode()
    t = re.sub(r"[^a-zA-Z0-9]+", "-", t).strip("-").lower()
    return (t or "sin-nombre")[:maxlen]
