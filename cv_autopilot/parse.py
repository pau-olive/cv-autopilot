"""Extracción del CV base (PDF/DOCX/TXT) a datos estructurados en YAML.

El texto se saca con herramientas deterministas (pdftotext / python-docx) y solo
después se usa la IA para ESTRUCTURARLO. La IA aquí no inventa: se le prohíbe
añadir nada que no aparezca literalmente en el texto extraído, y el resultado lo
revisa el candidato antes de usarlo (queda en data/cv_base.yaml, editable a mano).
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import yaml

from . import ai
from .config import CV_BASE, ORIGEN, log

# --------------------------------------------------------------------------- #
# Esquema
# --------------------------------------------------------------------------- #
ESQUEMA = """{
  "personal": {
    "nombre": "",
    "titular": "titular profesional corto, p.ej. 'Técnico en Sistemas Informáticos'",
    "email": "", "telefono": "", "ubicacion": "",
    "web": "", "github": "", "linkedin": ""
  },
  "perfil": "párrafo de perfil personal tal y como aparece en el CV",
  "experiencia": [
    {"puesto": "", "empresa": "", "fechas_texto": "tal cual aparece",
     "inicio": "AAAA-MM o AAAA", "fin": "AAAA-MM, AAAA o 'actualidad'",
     "ubicacion": "", "bullets": ["frase 1", "frase 2"],
     "tecnologias": ["tecnologías citadas en ese puesto"]}
  ],
  "formacion": [
    {"titulo": "", "centro": "", "fechas_texto": "",
     "inicio": "", "fin": "", "detalles": ""}
  ],
  "certificaciones": [
    {"nombre": "", "emisor": "", "fecha": "", "caducidad": "", "estado": "obtenida|en curso"}
  ],
  "habilidades": {"tecnicas": [], "blandas": []},
  "idiomas": [{"idioma": "", "nivel": "tal cual aparezca; '' si no consta"}],
  "proyectos": [{"nombre": "", "descripcion": "", "url": "", "tecnologias": []}],
  "otros": {"carnet_conducir": "", "disponibilidad": "", "intereses": []}
}"""

SISTEMA = (
    "Eres un parser de currículums. Conviertes el texto plano de un CV en JSON "
    "estructurado. REGLA ABSOLUTA: no inventes NADA. Si un dato no aparece en el "
    "texto, deja el campo como cadena vacía o lista vacía. No corrijas fechas, no "
    "deduzcas empresas, no añadas tecnologías que no estén escritas. Puedes "
    "normalizar mayúsculas y separar bullets, nada más. Responde en español."
)


def plantilla_vacia() -> dict:
    """Esqueleto con TODOs para rellenar a mano si no hay ningún CV de origen."""
    return {
        "personal": {
            "nombre": "TODO: nombre y apellidos",
            "titular": "TODO: titular profesional (p.ej. Técnico en Sistemas Informáticos)",
            "email": "TODO",
            "telefono": "TODO",
            "ubicacion": "TODO: ciudad",
            "web": "",
            "github": "",
            "linkedin": "",
        },
        "perfil": "TODO: 3-4 frases de perfil profesional.",
        "experiencia": [
            {
                "puesto": "TODO",
                "empresa": "TODO",
                "fechas_texto": "TODO: p.ej. Mayo 2023 - actualidad",
                "inicio": "",
                "fin": "",
                "ubicacion": "",
                "bullets": ["TODO: logro o responsabilidad"],
                "tecnologias": [],
            }
        ],
        "formacion": [
            {"titulo": "TODO", "centro": "TODO", "fechas_texto": "TODO",
             "inicio": "", "fin": "", "detalles": ""}
        ],
        "certificaciones": [],
        "habilidades": {"tecnicas": ["TODO"], "blandas": ["TODO"]},
        "idiomas": [{"idioma": "TODO", "nivel": ""}],
        "proyectos": [],
        "otros": {"carnet_conducir": "", "disponibilidad": "", "intereses": []},
    }


# --------------------------------------------------------------------------- #
# Extracción de texto
# --------------------------------------------------------------------------- #
def texto_de_pdf(ruta: Path) -> str:
    if shutil.which("pdftotext"):
        r = subprocess.run(
            ["pdftotext", "-layout", str(ruta), "-"],
            capture_output=True, text=True, timeout=120,
        )
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout
        log(f"pdftotext no devolvió texto: {r.stderr.strip()[:200]}")
    try:
        from pdfminer.high_level import extract_text  # type: ignore
        return extract_text(str(ruta))
    except ImportError as e:
        raise RuntimeError(
            "No hay forma de leer el PDF: instala poppler-utils (pdftotext) "
            f"o pdfminer.six ({e})"
        ) from e


def texto_de_docx(ruta: Path) -> str:
    import docx  # type: ignore

    d = docx.Document(str(ruta))
    partes = [p.text for p in d.paragraphs]
    for tabla in d.tables:
        for fila in tabla.rows:
            partes.append("\t".join(c.text for c in fila.cells))
    return "\n".join(partes)


def extraer_texto(ruta: Path) -> str:
    ext = ruta.suffix.lower()
    if ext == ".pdf":
        return texto_de_pdf(ruta)
    if ext in (".docx", ".doc"):
        return texto_de_docx(ruta)
    if ext in (".txt", ".md", ".markdown"):
        return ruta.read_text(encoding="utf-8", errors="replace")
    raise ValueError(f"Formato no soportado: {ext} ({ruta})")


def buscar_cv_origen() -> Path | None:
    """El PDF/DOCX más reciente de data/origen/."""
    candidatos = [
        p for p in ORIGEN.glob("*")
        if p.suffix.lower() in (".pdf", ".docx", ".doc", ".txt", ".md")
    ]
    if not candidatos:
        return None
    return max(candidatos, key=lambda p: p.stat().st_mtime)


# --------------------------------------------------------------------------- #
# Importación
# --------------------------------------------------------------------------- #
def importar(ruta: Path | None = None, perfil_ia: str = "long") -> dict:
    """Lee un CV de origen y devuelve los datos estructurados."""
    ruta = Path(ruta) if ruta else buscar_cv_origen()
    if ruta is None:
        raise FileNotFoundError(
            f"No hay ningún CV en {ORIGEN}. Deja ahí tu CV en PDF/DOCX "
            "o edita data/cv_base.yaml a mano."
        )
    log(f"leyendo {ruta}")
    texto = extraer_texto(ruta)
    if len(texto.strip()) < 80:
        raise RuntimeError(
            f"El texto extraído de {ruta} es demasiado corto ({len(texto)} chars). "
            "¿Es un PDF escaneado sin capa de texto?"
        )

    prompt = (
        "Estructura este CV en el siguiente esquema JSON exacto:\n\n"
        f"{ESQUEMA}\n\n"
        "Texto del CV (respeta literalmente empresas, puestos, fechas, centros y "
        "certificaciones; si algo no aparece, déjalo vacío):\n\n"
        "-----\n" + texto[:24000] + "\n-----"
    )
    datos = ai.preguntar_json(prompt, perfil=perfil_ia, system=SISTEMA)
    if not isinstance(datos, dict):
        raise RuntimeError("El modelo no devolvió un objeto JSON de CV")
    datos.setdefault("_origen", {})
    datos["_origen"] = {"fichero": str(ruta), "caracteres": len(texto)}
    return datos


def guardar(datos: dict, destino: Path = CV_BASE) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(
        "# CV base — fuente de verdad de cv-autopilot.\n"
        "# Todo lo que NO esté aquí, la IA tiene prohibido escribirlo en un CV.\n"
        "# Edítalo a mano cuando cambie algo real (nuevo puesto, certificación...).\n\n"
        + yaml.safe_dump(datos, allow_unicode=True, sort_keys=False, width=100),
        encoding="utf-8",
    )
    return destino


def cargar(origen: Path = CV_BASE) -> dict:
    if not origen.exists():
        raise FileNotFoundError(
            f"No existe {origen}. Ejecuta `bin/cv import` (o `bin/cv import --plantilla`)."
        )
    datos = yaml.safe_load(origen.read_text(encoding="utf-8"))
    if not isinstance(datos, dict):
        raise RuntimeError(f"{origen} no contiene un mapa YAML válido")
    return datos
