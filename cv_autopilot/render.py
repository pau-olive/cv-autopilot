"""Renderizado HTML -> PDF del CV adaptado y de la carta.

Motores soportados, por orden de preferencia (se detecta lo que haya instalado):
  1. weasyprint (CLI)  -> mejor soporte de @page y saltos de página
  2. chromium / google-chrome --headless --print-to-pdf
Ambos producen PDF con texto real seleccionable, que es lo que necesitan los ATS.
"""
from __future__ import annotations

import datetime as _dt
import re
import shutil
import sys
import subprocess
import tempfile
import unicodedata
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

from . import canva as _canva
from . import control as _control
from . import traduccion as _tr
from .enlaces import linkedin_texto, linkedin_url
from .config import PLANTILLAS, log

ETIQUETAS = {
    "es": {"perfil": "Perfil profesional", "experiencia": "Experiencia laboral",
           "habilidades": "Habilidades", "formacion": "Formación",
           "certificaciones": "Certificaciones", "idiomas": "Idiomas",
           "proyectos": "Proyectos", "carta": "Carta de presentación",
           "ref": "Ref", "saludo": "Estimado equipo de selección:",
           "despedida": "Un cordial saludo,", "perfil_personal": "Perfil personal",
           "contacto": "Contacto", "dominio_idiomas": "Dominio de idiomas"},
    "ca": {"perfil": "Perfil professional", "experiencia": "Experiència laboral",
           "habilidades": "Habilitats", "formacion": "Formació",
           "certificaciones": "Certificacions", "idiomas": "Idiomes",
           "proyectos": "Projectes", "carta": "Carta de presentació",
           "ref": "Ref", "saludo": "Benvolgut equip de selecció:",
           "despedida": "Ben cordialment,", "perfil_personal": "Perfil personal",
           "contacto": "Contacte", "dominio_idiomas": "Domini d'idiomes"},
    "en": {"perfil": "Professional profile", "experiencia": "Work experience",
           "habilidades": "Skills", "formacion": "Education",
           "certificaciones": "Certifications", "idiomas": "Languages",
           "proyectos": "Projects", "carta": "Cover letter",
           "ref": "Ref", "saludo": "Dear Hiring Team,",
           "despedida": "Kind regards,", "perfil_personal": "Profile",
           "contacto": "Contact", "dominio_idiomas": "Languages"},
}

# 8/11: nombres de los grupos de habilidades por idioma (antes fijos en castellano)
_GRUPOS = {
    "es": {"tecnicas": "Técnicas", "blandas": "Blandas", "herramientas": "Herramientas", "idiomas": "Idiomas", "otras": "Otras"},
    "ca": {"tecnicas": "Tècniques", "blandas": "Transversals", "herramientas": "Eines", "idiomas": "Idiomes", "otras": "Altres"},
    "en": {"tecnicas": "Technical", "blandas": "Soft skills", "herramientas": "Tools", "idiomas": "Languages", "otras": "Other"},
}
for _k, _v in ETIQUETAS.items():
    _v["grupos"] = _GRUPOS[_k]

PLANTILLAS_CV = {"canva": "cv_canva.html", "clasico": "cv_clasico.html",
                 "dos-columnas": "cv_dos_columnas.html"}


# --------------------------------------------------------------------------- #
# Motor PDF
# --------------------------------------------------------------------------- #
def motor_disponible() -> tuple[str, str]:
    """Devuelve (nombre_motor, ruta_binario). Lanza RuntimeError si no hay ninguno."""
    # 8/11: sin ~/.local/bin en el PATH (ssh, cron) caia a Chromium, que no
    # pinta el fondo de @page: barra lateral en blanco y texto invisible.
    wp = shutil.which("weasyprint") or next(
        (str(p) for p in (Path.home() / ".local/bin/weasyprint",
                          Path(sys.executable).parent / "weasyprint") if p.exists()), None)
    if wp and _weasyprint_funciona(wp):
        return "weasyprint", wp
    for nombre in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable"):
        b = shutil.which(nombre)
        if b:
            return "chromium", b
    raise RuntimeError(
        "No hay motor de PDF. Instala uno:\n"
        "  sudo apt install chromium        # o\n"
        "  pipx install weasyprint          # necesita libpango"
    )


_WP_OK: bool | None = None


def _weasyprint_funciona(binario: str) -> bool:
    """weasyprint puede estar instalado pero roto (falta libpango). Se prueba una vez."""
    global _WP_OK
    if _WP_OK is not None:
        return _WP_OK
    with tempfile.TemporaryDirectory() as d:
        h, o = Path(d) / "t.html", Path(d) / "t.pdf"
        h.write_text("<html><body><p>ok</p></body></html>", encoding="utf-8")
        try:
            r = subprocess.run([binario, str(h), str(o)],
                               capture_output=True, text=True, timeout=90)
            _WP_OK = (r.returncode == 0 and o.exists() and o.stat().st_size > 500) or None
        except (OSError, subprocess.SubprocessError):
            _WP_OK = None
    if not _WP_OK:
        log("weasyprint no respondió en la prueba (¿servidor saturado?)")
    return bool(_WP_OK)


def _ruta_weasyprint() -> str | None:
    return shutil.which("weasyprint") or next(
        (str(p) for p in (Path.home() / ".local/bin/weasyprint",
                          Path(sys.executable).parent / "weasyprint") if p.exists()), None)


class _Candado:
    """Un solo PDF a la vez en todo el servidor (fcntl sobre un fichero)."""
    def __enter__(self):
        import fcntl
        from .config import DATA
        self.f = open(DATA / ".pdf.lock", "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        import fcntl
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def html_a_pdf(html: str, destino: Path, exigir_weasyprint: bool = False) -> Path:
    import time
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    errores = []
    with tempfile.TemporaryDirectory() as d:
        tmp_html = Path(d) / "doc.html"
        tmp_html.write_text(html, encoding="utf-8")

        wp = _ruta_weasyprint()
        if wp:
            # --pdf-tags: PDF etiquetado (orden de lectura correcto para ATS)
            for intento in range(1, 4):
                if destino.exists():
                    destino.unlink()
                try:
                    with _Candado():
                        r = subprocess.run([wp, "--encoding", "utf-8", "--pdf-tags", str(tmp_html), str(destino)],
                                           capture_output=True, text=True, timeout=300)
                    if destino.exists() and destino.stat().st_size >= 800:
                        log(f"PDF generado con weasyprint: {destino} ({destino.stat().st_size // 1024} KB)")
                        return destino
                    errores.append(f"intento {intento}: código {r.returncode} {(r.stderr or '')[:200]}")
                except subprocess.TimeoutExpired:
                    errores.append(f"intento {intento}: tardó más de 300 s (servidor saturado)")
                log(f"weasyprint falló ({errores[-1]}); reintento")
                time.sleep(10 * intento)
        else:
            errores.append("weasyprint no está instalado")

        if exigir_weasyprint:
            raise RuntimeError("No se pudo generar el PDF con WeasyPrint (la plantilla canva no se puede "
                               "hacer con Chromium, saldría la barra en blanco): " + " | ".join(errores))

        for nombre in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable"):
            b = shutil.which(nombre)
            if not b:
                continue
            cmd = [b, "--headless", "--disable-gpu", "--no-sandbox",
                   "--no-pdf-header-footer", "--run-all-compositor-stages-before-draw",
                   "--virtual-time-budget=4000", f"--print-to-pdf={destino}", f"file://{tmp_html}"]
            try:
                with _Candado():
                    subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            except subprocess.TimeoutExpired:
                errores.append("chromium tardó más de 300 s")
                continue
            if destino.exists() and destino.stat().st_size >= 800:
                log(f"PDF generado con chromium (weasyprint falló): {destino}")
                return destino
        raise RuntimeError("No se pudo generar el PDF: " + " | ".join(errores))


# --------------------------------------------------------------------------- #
# Plantillas
# --------------------------------------------------------------------------- #
def _entorno() -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(PLANTILLAS)),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["linkedin_url"] = linkedin_url
    env.filters["linkedin_texto"] = linkedin_texto
    return env


def _etiquetas(idioma: str) -> dict:
    return ETIQUETAS.get((idioma or "es")[:2].lower(), ETIQUETAS["es"])


def _fecha_mm_aaaa(iso: str) -> str:
    """'2026-06' -> '06/2026'. Formato que los ATS reconocen sin ambigüedad
    (Jobscan solo acepta MM/AA, MM/AAAA o Mes AAAA en inglés)."""
    m = re.fullmatch(r"(\d{4})-(\d{2})", str(iso or "").strip())
    return f"{m.group(2)}/{m.group(1)}" if m else str(iso or "")


def _certs_formato_ats(certificaciones: list) -> list:
    salida = []
    for c in certificaciones or []:
        if not isinstance(c, dict):
            salida.append(c)
            continue
        c = dict(c)
        if str(c.get("estado", "")).strip().lower() in ("en curso", "cursando"):
            c["fecha"] = "En curso"
        else:
            c["fecha"] = _fecha_mm_aaaa(c.get("fecha", ""))
        salida.append(c)
    return salida


def cv_a_html(cv: dict, plantilla: str = "canva", idioma: str = "es",
              base: dict | None = None) -> str:
    nombre = PLANTILLAS_CV.get(plantilla)
    if not nombre:
        raise ValueError(f"Plantilla desconocida: {plantilla}. "
                         f"Opciones: {list(PLANTILLAS_CV)}")
    env = _entorno()
    contexto = dict(
        cv=cv,
        p=cv.get("personal", {}),
        t=_etiquetas(idioma),
        idioma=idioma,
        css=Markup((PLANTILLAS / "base.css").read_text(encoding="utf-8")),
        fuentes=(PLANTILLAS / "fuentes").as_uri(),
    )
    if plantilla in ("clasico", "dos-columnas"):
        cv = dict(cv)
        cv["certificaciones"] = _certs_formato_ats(cv.get("certificaciones"))
        contexto["cv"] = cv
    if plantilla == "canva":
        cv = dict(cv)
        cv["idiomas"] = _canva.idiomas_con_barra(cv, base)
        l1, l2 = _canva.nombre_partido((cv.get("personal") or {}).get("nombre", ""))
        contexto.update(
            cv=cv,
            foto=_canva.foto_datauri((cv.get("personal") or {}).get("nombre", "")),
            icono=_canva.icono,
            anillo_svg=_canva.anillo_svg,
            anillos=_canva.anillos(cv, base),
            hab=_canva.caja_habilidades(cv, base),
            cert_fecha=lambda c: _tr.fragmentos(_canva.cert_fecha(c), idioma),
            cert_padding=_canva.cert_padding(cv),
            aire=_canva.aire_pagina1(cv),
            nombre_l1=l1,
            nombre_l2=l2,
        )
    return env.get_template(nombre).render(**contexto)


_DESPEDIDAS = ("atentamente", "un cordial saludo", "cordialmente", "saludos",
               "atentament", "ben cordialment", "sincerely", "best regards",
               "kind regards", "yours faithfully", "yours sincerely")


def _es_cierre_firma(par: str, nombre: str) -> bool:
    """¿Esta línea es un hueco o el nombre? (sobra: la plantilla ya firma)"""
    t = par.strip()
    if re.fullmatch(r"\[[^\]]*\]", t):
        return True
    n = " ".join(unicodedata.normalize("NFKD", t).encode("ascii", "ignore")
                 .decode().lower().replace(",", " ").split())
    nom = " ".join(unicodedata.normalize("NFKD", nombre or "")
                   .encode("ascii", "ignore").decode().lower().split())
    return bool(nom) and n == nom


def _es_cierre(par: str, nombre: str) -> bool:
    """¿Este párrafo es solo la despedida/firma? (la plantilla ya las pone)"""
    t = par.strip()
    if len(t) > 90:                      # un párrafo largo es contenido, no firma
        return False
    n = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()
    n = " ".join(n.replace(",", " ").replace(".", " ").split())
    if not n:
        return True
    if re.fullmatch(r"\[[^\]]*\]", t):    # hueco suelto: "[Tu Nombre]"
        return True
    if nombre and n == " ".join(unicodedata.normalize("NFKD", nombre)
                                .encode("ascii", "ignore").decode().lower().split()):
        return True
    return any(n.startswith(d) for d in _DESPEDIDAS)


def carta_a_html(cv: dict, oferta: dict, idioma: str = "es") -> str:
    carta = dict(cv.get("carta") or {})
    nombre = (cv.get("personal") or {}).get("nombre", "")
    # La plantilla firma con el nombre real: de la despedida solo se queda la
    # fórmula de cortesía. Se tiran los huecos tipo "[Tu Nombre]" y el nombre
    # repetido, vengan en la misma línea o en la siguiente.
    lineas = [l.strip() for l in str(carta.get("despedida", "")).splitlines()]
    lineas = [l for l in lineas if l and not _es_cierre_firma(l, nombre)]
    carta["despedida"] = (lineas[0].rstrip(",").strip() + "," if lineas else "")
    # 27/10: una carta en inglés salió firmada "Atentamente,". Si la fórmula
    # no es del idioma de la carta, se usa la de la plantilla de ese idioma.
    _desp = " ".join(unicodedata.normalize("NFKD", carta["despedida"]).encode(
        "ascii", "ignore").decode().lower().replace(",", " ").split())
    _por_idioma = {"es": ("atentamente", "un cordial saludo", "cordialmente", "saludos"),
                   "ca": ("atentament", "ben cordialment", "salutacions", "cordialment"),
                   "en": ("sincerely", "best regards", "kind regards", "yours", "regards")}
    _idi = (idioma or "es")[:2].lower()
    if _desp and _idi in _por_idioma and not any(
            _desp.startswith(f) for f in _por_idioma[_idi]):
        carta["despedida"] = _etiquetas(_idi)["despedida"]
    cuerpo = str(carta.get("cuerpo", "")).strip()
    parrafos = [p.strip() for p in re.split(r"\n\s*\n", cuerpo) if p.strip()] or [cuerpo]
    # La plantilla ya firma: si la IA cerró el cuerpo con su propia despedida o
    # con un hueco tipo "[Tu Nombre]", se quita para no duplicar la firma.
    while parrafos and _es_cierre(parrafos[-1], nombre):
        parrafos.pop()
    if not parrafos:
        parrafos = [cuerpo]
    env = _entorno()
    return env.get_template("carta.html").render(
        cv=cv,
        carta=carta,
        cuerpo_parrafos=parrafos,
        p=cv.get("personal", {}),
        oferta=oferta,
        t=_etiquetas(idioma),
        idioma=idioma,
        fecha=_dt.date.today().strftime("%d/%m/%Y"),
        css=Markup((PLANTILLAS / "base.css").read_text(encoding="utf-8")),
    )


def cv_a_texto(cv: dict, idioma: str = "es") -> str:
    """Versión en texto plano, para formularios web que piden pegar el CV."""
    t = _etiquetas(idioma)
    p = cv.get("personal", {})
    out = [p.get("nombre", ""), cv.get("titular") or p.get("titular", "")]
    out.append(" | ".join(x for x in (p.get("email"), p.get("telefono"),
                                      p.get("ubicacion"), p.get("web"),
                                      linkedin_url(p.get("linkedin"))) if x))
    if cv.get("perfil"):
        out += ["", t["perfil"].upper(), cv["perfil"]]
    if cv.get("experiencia"):
        out += ["", t["experiencia"].upper()]
        for e in cv["experiencia"]:
            out.append(f"{e.get('puesto','')} — {e.get('empresa','')} "
                       f"({e.get('fechas_texto','')})")
            out += [f"  - {b}" for b in e.get("bullets") or []]
    if cv.get("habilidades"):
        def _et(h):
            return h.get("nombre", "") if isinstance(h, dict) else str(h)
        hab = cv["habilidades"]
        out += ["", t["habilidades"].upper()]
        if isinstance(hab, dict):
            for grupo, lista in hab.items():
                if lista:
                    _m = t["grupos"]
                    out.append(f"{_m.get(grupo, str(grupo).capitalize())}: "
                               + ", ".join(_et(h) for h in lista))
        else:
            out.append(", ".join(_et(h) for h in hab))
    if cv.get("formacion"):
        out += ["", t["formacion"].upper()]
        out += [f"{f.get('titulo','')} — {f.get('centro','')} ({f.get('fechas_texto','')})"
                for f in cv["formacion"]]
    if cv.get("certificaciones"):
        out += ["", t["certificaciones"].upper()]
        for c in cv["certificaciones"]:
            if isinstance(c, dict):
                _est = str(c.get("estado", "")).strip().lower()
                _cuando = ("en curso" if _est in ("en curso", "cursando")
                           else _fecha_mm_aaaa(c.get("fecha", "")))
                out.append(f"{c.get('nombre','')} — {c.get('emisor','')} "
                           f"({_cuando})".replace(" — ()", "").replace(" ()", ""))
            else:
                out.append(str(c))
    if cv.get("idiomas"):
        out += ["", t["idiomas"].upper()]
        out += [f"{i.get('idioma','')}: {i.get('nivel','')}".rstrip(": ")
                for i in cv["idiomas"]]
    return "\n".join(out).strip() + "\n"


# --------------------------------------------------------------------------- #
# API principal
# --------------------------------------------------------------------------- #
def render(cv: dict, oferta: dict, base_salida: Path,
           plantilla: str = "canva", idioma: str | None = None,
           base: dict | None = None) -> dict[str, Path]:
    """Genera CV en PDF, carta en PDF y CV en texto. Devuelve las rutas."""
    idioma = idioma or oferta.get("idioma_oferta") or "es"
    base_salida = Path(base_salida)
    base_salida.parent.mkdir(parents=True, exist_ok=True)

    if base is None:  # 8/11: sin base, barras al 100 % y sin control posible
        import yaml
        from .config import CV_BASE
        base = yaml.safe_load(CV_BASE.read_text(encoding="utf-8")) or {}

    # 8/11: CV entero en el idioma de la oferta, con traducciones FIJAS del base
    cv_pintar, sin_traducir = _tr.traducir_cv(cv, idioma, base)

    rutas: dict[str, Path] = {}
    pdf_cv = base_salida.with_name(base_salida.name + "-cv.pdf")
    html_cv = _tr.fragmentos(cv_a_html(cv_pintar, plantilla, idioma, base), idioma)
    html_a_pdf(html_cv, pdf_cv, exigir_weasyprint=(plantilla == "canva"))
    rutas["cv_pdf"] = pdf_cv

    txt = base_salida.with_name(base_salida.name + "-cv.txt")
    txt.write_text(_tr.fragmentos(cv_a_texto(cv_pintar, idioma), idioma), encoding="utf-8")
    rutas["cv_txt"] = txt

    if (cv.get("carta") or {}).get("cuerpo"):
        pdf_carta = base_salida.with_name(base_salida.name + "-carta.pdf")
        # la carta ya viene redactada en su idioma; solo se traduce la cabecera
        carta_cv = {**cv, "personal": cv_pintar.get("personal") or cv.get("personal") or {}}
        html_a_pdf(carta_a_html(carta_cv, oferta, idioma), pdf_carta)
        rutas["carta_pdf"] = pdf_carta

    # 8/11: CONTROL DE CALIDAD OBLIGATORIO. Si falla, no se entrega nada.
    fallos = _control.revisar(rutas, cv_pintar, oferta, idioma, plantilla, base,
                              html_cv, sin_traducir)
    if fallos:
        for k in ("cv_pdf", "carta_pdf", "cv_txt"):
            f = rutas.get(k)
            if f and Path(f).exists():
                Path(f).rename(Path(f).with_name(Path(f).stem + ".RECHAZADO" + Path(f).suffix))
        from .config import notificar
        quien = f"{oferta.get('puesto', '?')} @ {oferta.get('empresa', '?')}"
        notificar("cv-autopilot: CV RECHAZADO por el control de calidad (" + quien + "):\n- "
                  + "\n- ".join(fallos[:6]))
        raise RuntimeError("Control de calidad: el CV no se entrega porque:\n- " + "\n- ".join(fallos))
    log(f"control de calidad OK ({idioma}, {plantilla})")
    return rutas
