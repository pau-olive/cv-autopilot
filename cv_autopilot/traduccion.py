"""Traducción FIEL del CV a inglés y catalán (8/11/2026).

El CV se adapta y se valida SIEMPRE en castellano contra data/cv_base.yaml
(modo fiel). Solo al pintarlo, si la oferta está en inglés o catalán, cada
texto del base se sustituye por su traducción fija de data/traducciones.yaml.

  * El diccionario se genera una vez (`cv traducir-base`) y se puede
    revisar y corregir a mano: lo que esté ahí es lo que sale, siempre igual.
  * Si el base cambia y falta una frase, se traduce en ese momento, se
    comprueba (mismas cifras, nombres propios y tecnologías) y se guarda.
  * Si aun así no hay traducción buena: las habilidades sueltas se omiten y el
    resto se queda en castellano, y el control de calidad lo avisa.
"""
from __future__ import annotations

import copy
import re
import threading

import yaml

from . import ai
from .config import DATA, log

DICC = DATA / "traducciones.yaml"
LENGUAS = {"en": "inglés (británico, registro profesional de CV)", "ca": "catalán (registro profesional de CV)"}
_LOCK = threading.Lock()

# Palabras sueltas de fechas y estados (no pasan por la IA)
FRAGMENTOS = {
    "en": [("Actualidad", "Present"), ("En curso", "In progress"), ("en curso", "in progress")],
    "ca": [("Actualidad", "Actualitat"), ("En curso", "En curs"), ("en curso", "en curs")],
}


def fragmentos(texto: str, idioma: str) -> str:
    for a, b in FRAGMENTOS.get((idioma or "es")[:2], []):
        texto = texto.replace(a, b)
    return texto


def cargar() -> dict:
    if DICC.exists():
        d = yaml.safe_load(DICC.read_text(encoding="utf-8")) or {}
    else:
        d = {}
    for k in LENGUAS:
        d.setdefault(k, {})
    return d


def guardar(d: dict) -> None:
    cab = ("# Traducciones FIJAS del CV base (cv_autopilot/traduccion.py).\n"
           "# Clave = texto exacto de cv_base.yaml; valor = como sale en el CV.\n"
           "# Se puede corregir a mano: lo que pongas aquí es lo que sale.\n")
    DICC.write_text(cab + yaml.safe_dump(d, allow_unicode=True, sort_keys=True, width=200), encoding="utf-8")


def _textos_hab(hab) -> list[str]:
    if isinstance(hab, dict):
        items = [h for g in hab.values() for h in (g or [])]
    else:
        items = list(hab or [])
    return [(h.get("nombre", "") if isinstance(h, dict) else str(h)).strip() for h in items]


def textos_base(base: dict) -> list[str]:
    """Todo lo del base que sale en el CV y está en castellano."""
    t = [(base.get("personal") or {}).get("titular", ""), re.sub(r"\s+", " ", str(base.get("perfil") or ""))]
    for e in base.get("experiencia") or []:
        t += [e.get("puesto", "")] + list(e.get("bullets") or [])
    for f in base.get("formacion") or []:
        t.append(f.get("titulo", ""))
    for i in base.get("idiomas") or []:
        if isinstance(i, dict):
            t += [i.get("idioma", ""), i.get("nivel", "")]
    t += _textos_hab(base.get("habilidades"))
    for pr in base.get("proyectos") or []:
        if isinstance(pr, dict):
            t += [pr.get("nombre", ""), pr.get("descripcion", "")]
    vistos, out = set(), []
    for x in t:
        x = str(x or "").strip()
        if x and x not in vistos:
            vistos.add(x)
            out.append(x)
    return out


_PROPIOS = re.compile(r"\b(?:[A-Z][A-Za-z0-9.+#-]*[A-Z0-9.+#][A-Za-z0-9.+#-]*|[A-Z][a-z]+\.js|Python|Docker|Linux|Windows|Amazon)\b")


def _traduccion_valida(orig: str, trad: str) -> bool:
    """Una traducción no puede añadir ni quitar cifras, siglas o tecnologías."""
    if not trad or not trad.strip():
        return False
    if not (0.4 <= len(trad) / max(1, len(orig)) <= 2.2):
        return False
    if sorted(re.findall(r"\d+", orig)) != sorted(re.findall(r"\d+", trad)):
        return False
    for p in set(_PROPIOS.findall(orig)):
        if p not in trad and not (p == "IA" and "AI" in trad):  # IA -> AI en inglés
            return False
    if re.search(r"[\[\]{}]|mention the word|\bRM[A-Za-z0-9+/]{10,}", trad, re.I):
        return False
    return True


def completar(textos: list[str], idioma: str, d: dict | None = None) -> dict:
    """Traduce con IA lo que falte del diccionario, lo comprueba y lo guarda."""
    idioma = idioma[:2]
    with _LOCK:
        d = d or cargar()
        faltan = [t for t in textos if t not in d[idioma]]
        if not faltan:
            return d
        prompt = (
            f"Traduce al {LENGUAS[idioma]} estas frases de un currículum. Traducción FIEL: "
            "no añadas, quites ni mejores nada; mismo sentido y longitud parecida. "
            "Deja igual nombres propios, empresas, siglas, tecnologías y cifras. "
            "Los nombres de idioma y niveles en MAYÚSCULAS se quedan en mayúsculas. "
            'Devuelve SOLO un JSON {"<frase original exacta>": "<traducción>"} con todas las frases.\n\n'
            + "\n".join(f"- {t}" for t in faltan))
        try:
            r = ai.preguntar_json(prompt, perfil="smart")
        except Exception as e:  # noqa: BLE001
            log(f"traducción {idioma}: la IA falló ({e}); se queda lo que había")
            return d
        nuevas = 0
        for t in faltan:
            tr = (r or {}).get(t) if isinstance(r, dict) else None
            if isinstance(tr, str) and _traduccion_valida(t, tr):
                d[idioma][t] = tr.strip()
                nuevas += 1
            else:
                log(f"traducción {idioma} rechazada para: {t!r} -> {tr!r}")
        if nuevas:
            guardar(d)
        return d


def traducir_cv(cv: dict, idioma: str, base: dict | None = None) -> tuple[dict, list[str]]:
    """Devuelve (cv traducido, textos que se quedaron en castellano)."""
    idioma = (idioma or "es")[:2].lower()
    if idioma not in LENGUAS:
        return cv, []
    from . import canva  # el % de las barras se fija ANTES de cambiar los nombres
    cv = copy.deepcopy(cv)
    cv["idiomas"] = canva.idiomas_con_barra(cv, base)

    p = dict(cv.get("personal") or {})
    # 8/11: si la IA no dio enfoque, el perfil es el del base (en castellano)
    perfil_base = re.sub(r"\s+", " ", str((base or {}).get("perfil") or ""))
    es_perfil_base = bool(perfil_base) and re.sub(r"\s+", " ", str(cv.get("perfil") or "")) == perfil_base
    textos = [p.get("titular", "")] + ([perfil_base] if es_perfil_base else [])
    for e in cv.get("experiencia") or []:
        textos += [e.get("puesto", "")] + list(e.get("bullets") or [])
    for f in cv.get("formacion") or []:
        textos.append(f.get("titulo", ""))
    for i in cv.get("idiomas") or []:
        textos += [i.get("idioma", ""), i.get("nivel", "")]
    textos += _textos_hab(cv.get("habilidades"))
    for pr in cv.get("proyectos") or []:
        if isinstance(pr, dict):
            textos += [pr.get("nombre", ""), pr.get("descripcion", "")]
    textos = [t for t in dict.fromkeys(str(x or "").strip() for x in textos) if t]

    d = cargar()
    if any(t not in d[idioma] for t in textos):
        d = completar(textos, idioma, d)
    tab = d[idioma]
    sin = []

    def tr(s):
        s0 = str(s or "").strip()
        if not s0:
            return s
        if s0 in tab:
            return tab[s0]
        sin.append(s0)
        return s

    if p.get("titular"):
        p["titular"] = tr(p["titular"])
    if es_perfil_base:
        cv["perfil"] = tr(perfil_base)
    cv["personal"] = p
    for e in cv.get("experiencia") or []:
        e["puesto"] = tr(e.get("puesto"))
        e["empresa"] = tab.get(str(e.get("empresa") or "").strip(), e.get("empresa"))
        e["bullets"] = [tr(b) for b in e.get("bullets") or []]
        e["fechas_texto"] = fragmentos(str(e.get("fechas_texto", "")), idioma)
    for f in cv.get("formacion") or []:
        f["titulo"] = tr(f.get("titulo"))
        f["fechas_texto"] = fragmentos(str(f.get("fechas_texto", "")), idioma)
    for i in cv.get("idiomas") or []:
        i["idioma"] = tr(i.get("idioma"))
        i["nivel"] = tr(i.get("nivel"))
    cv["proyectos"] = [({**pr, "nombre": tr(pr.get("nombre")), "descripcion": tr(pr.get("descripcion"))}
                        if isinstance(pr, dict) else pr) for pr in cv.get("proyectos") or []]

    # habilidades: la que no tenga traducción buena se omite (no se mezcla idioma)
    def hab_lista(lista):
        out = []
        for h in lista or []:
            n = (h.get("nombre", "") if isinstance(h, dict) else str(h)).strip()
            if n in tab:
                out.append({**h, "nombre": tab[n]} if isinstance(h, dict) else tab[n])
        return out
    hab = cv.get("habilidades")
    if isinstance(hab, dict):
        cv["habilidades"] = {g: hab_lista(l) for g, l in hab.items()}
    elif hab:
        cv["habilidades"] = hab_lista(hab)
    return cv, sin
