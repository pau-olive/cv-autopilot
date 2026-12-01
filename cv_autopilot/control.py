"""Control de calidad OBLIGATORIO de cada CV y carta (8/11/2026).

Se ejecuta dentro de render.render(), así que lo pasa TODO lo que se genera
(web, API, terminal, re-render del editor). Si algo no está bien, los PDF
se renombran a *.RECHAZADO.pdf, se avisa (si hay CV_NOTIFY_CMD) y se lanza un error:
nunca se entrega un CV roto como si estuviera bien.

Qué mira, sobre el PDF de verdad (no sobre lo que se pretendía pintar):
  * que existan, tengan texto seleccionable y el número de páginas esperado;
  * nombre, correo y teléfono presentes;
  * nada de basura: trampas anti-bot de portales (RemoteOK), acentos rotos,
    huecos tipo [Tu Nombre], restos de plantilla ({{ }}, None);
  * idioma: títulos y carta en el idioma pedido, sin frases sin traducir;
  * plantilla canva: la barra lateral azul pintada de verdad (píxeles) y las
    barras de idiomas con el % del CV base (inglés Intermedio = 50 %, no 100);
  * la carta nombra a la empresa de la oferta.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

BASURA = re.compile(  # sin re.I: "None"/"null" solo como restos de código, no "none" del inglés
    r"(?i:mention the word)|\bRM[A-Za-z0-9+/]{10,}={0,2}|Ã[\x80-\xbf¡-ÿ]|Â[¡-¿\s]|ð\S|"
    r"\[[^\]\n]{1,40}\]|\{\{|\}\}|\{%|\bNone\b|\bundefined\b|\bnull\b|"
    r"(?i:\bi am an? (?:llm|ai\b)|llm alert|pineapple)")

TITULOS = {
    "es": ["EXPERIENCIA", "FORMACI"],
    "en": ["EXPERIENCE", "EDUCATION"],
    "ca": ["EXPERIÈNCIA", "FORMACIÓ"],
}
_PALABRAS = {
    "es": {"de", "el", "la", "y", "que", "en", "los", "mi", "con", "para", "del", "las", "una"},
    "en": {"the", "and", "of", "to", "in", "my", "with", "for", "i", "a", "your", "have"},
    "ca": {"i", "de", "la", "el", "amb", "els", "per", "les", "meva", "que", "una", "en", "he"},
}


def _texto_pdf(p: Path) -> str:
    """Texto del PDF tal y como lo leería un ATS (pdftotext; PyMuPDF si no está)."""
    if shutil.which("pdftotext"):
        r = subprocess.run(["pdftotext", "-layout", str(p), "-"], capture_output=True, text=True, timeout=60)
        return r.stdout or ""
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    with fitz.open(str(p)) as d:
        return "\n".join(pag.get_text() for pag in d)


def _paginas(p: Path) -> int:
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    with fitz.open(str(p)) as d:
        return d.page_count


def _idioma_texto(t: str) -> str:
    pal = re.findall(r"[a-zàèéíòóúïüç·']+", t.lower())
    if len(pal) < 30:
        return "?"
    # catalán: marcas propias que el castellano no tiene
    if sum(w in ("amb", "els", "meva", "aquesta", "també", "és") for w in pal) >= 3:
        return "ca"
    cuenta = {k: sum(w in v for w in pal) for k, v in _PALABRAS.items() if k != "ca"}
    return max(cuenta, key=cuenta.get)


def _barra_azul(pdf: Path) -> list[str]:
    """La barra lateral de canva debe estar pintada (#001379) en las 2 páginas."""
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    fallos = []
    with fitz.open(str(pdf)) as d:
        for n, pag in enumerate(d):
            pix = pag.get_pixmap(dpi=20)
            x, y = int(pix.width * 0.02), int(pix.height * 0.5)
            r, g, b = pix.pixel(x, y)[:3]
            if not (r < 60 and g < 70 and b > 90):
                fallos.append(f"página {n + 1}: la barra lateral azul no está pintada "
                              f"(color {r},{g},{b}); el texto blanco sería invisible")
    return fallos


def revisar(rutas: dict, cv: dict, oferta: dict, idioma: str, plantilla: str,
            base: dict | None, html_cv: str, sin_traducir: list[str]) -> list[str]:
    idioma = (idioma or "es")[:2].lower()
    p = cv.get("personal") or {}
    fallos: list[str] = []

    pdf = Path(rutas.get("cv_pdf", ""))
    if not pdf.exists() or pdf.stat().st_size < 5000:
        return ["el PDF del CV no se generó"]
    t = _texto_pdf(pdf)
    if len(t.strip()) < 800:
        fallos.append("el PDF del CV casi no tiene texto seleccionable")
    n = _paginas(pdf)
    if not 1 <= n <= 2:
        fallos.append(f"el CV tiene {n} páginas (se esperan 1-2)")
    plano = re.sub(r"\s+", " ", t)
    for etiqueta, dato in (("nombre", p.get("nombre", "")), ("correo", p.get("email", "")),
                           ("teléfono", p.get("telefono", ""))):
        if dato and re.sub(r"\s+", " ", dato).split(" ")[-1].upper() not in plano.upper():
            fallos.append(f"falta el {etiqueta} en el CV")
    for m in BASURA.finditer(t):
        fallos.append(f"texto basura en el CV: {m.group(0)!r}")
        break
    for tit in TITULOS.get(idioma, []):
        if tit not in t.upper():
            fallos.append(f"el CV no tiene el título «{tit}…» del idioma {idioma}")
    for otro, tits in TITULOS.items():
        if otro != idioma and all(x in t.upper() for x in tits) and not all(x in t.upper() for x in TITULOS.get(idioma, [])):
            fallos.append(f"el CV tiene los títulos en {otro} en vez de {idioma}")
    # 8/11: el perfil también tiene que estar en el idioma pedido
    li_perfil = _idioma_texto(str(cv.get("perfil") or "") * 3)
    if li_perfil not in ("?", idioma):
        fallos.append(f"el perfil está en {li_perfil}, no en {idioma}")
    if sin_traducir:
        fallos.append(f"{len(sin_traducir)} texto(s) del CV sin traducir a {idioma}: "
                      + "; ".join(s[:50] for s in sin_traducir[:3]))

    if plantilla == "canva":
        fallos += _barra_azul(pdf)
        esperadas = [float(i.get("nivel_pct")) for i in (base or {}).get("idiomas") or []
                     if isinstance(i, dict) and i.get("nivel_pct") is not None]
        pintadas = [float(x) for x in re.findall(r'class="barra"><i style="width: ([\d.]+)%', html_cv)]
        if esperadas and pintadas != esperadas:
            fallos.append(f"barras de idiomas {pintadas} no cuadran con el CV base {esperadas}")

    carta = Path(rutas.get("carta_pdf", "")) if rutas.get("carta_pdf") else None
    if carta:
        if not carta.exists():
            fallos.append("la carta no se generó")
        else:
            tc = _texto_pdf(carta)
            if _paginas(carta) != 1:
                fallos.append("la carta ocupa más de una página")
            if len(tc.strip()) < 600:
                fallos.append("la carta está casi vacía")
            for m in BASURA.finditer(tc):
                fallos.append(f"texto basura en la carta: {m.group(0)!r}")
                break
            if p.get("nombre") and p["nombre"].split()[0].upper() not in tc.upper():
                fallos.append("la carta no está firmada con tu nombre")
            emp = [w for w in re.findall(r"[\wÀ-ÿ.&'-]{3,}", oferta.get("empresa") or "")
                   if w.lower() not in ("llc", "inc", "ltd", "s.l", "s.a", "gmbh", "the", "group", "sl", "sa")]
            if emp and not any(w.lower() in tc.lower() for w in emp):
                fallos.append(f"la carta no nombra a la empresa ({oferta.get('empresa')})")
            cuerpo = tc.split("\n", 12)[-1]
            li = _idioma_texto(cuerpo)
            if li not in ("?", idioma):
                fallos.append(f"la carta parece escrita en {li}, no en {idioma}")
    return fallos
