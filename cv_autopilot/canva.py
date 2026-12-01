"""Piezas de la plantilla 'canva': foto, iconos, anillos y formatos.

Todo lo visual de aquí sale de medir con PyMuPDF un CV diseñado en Canva
(tipografías, cuerpos, sangrías y colores). Los porcentajes de los
anillos y de las barras de idiomas NO se inventan: viven en data/cv_base.yaml
porque son datos suyos, no decoración del motor.
"""
from __future__ import annotations

import base64
import math
from pathlib import Path

from markupsafe import Markup

from .config import PLANTILLAS

ACTIVOS = PLANTILLAS / "activos"

NAVY = "#001379"
PLACA = "#A5B2F8"       # fondo de los iconos de contacto
ANILLO_CLARO = "#EFEFEF"
ANILLO_OSCURO = "#000000"


# --------------------------------------------------------------------------- #
# Foto
# --------------------------------------------------------------------------- #
def foto_datauri(nombre: str = "") -> str:
    """La foto recortada en círculo, incrustada para no depender de rutas.

    Se busca en data/foto.png (privada, fuera del repositorio). Si no hay foto,
    se pinta un avatar con las iniciales en los colores de la plantilla.
    """
    from .config import DATA
    for f in (DATA / "foto.png", ACTIVOS / "foto.png"):
        if f.exists():
            return "data:image/png;base64," + base64.b64encode(f.read_bytes()).decode("ascii")
    iniciales = "".join(p[0] for p in (nombre or "").split()[:2]).upper() or "CV"
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
           f'<circle cx="50" cy="50" r="50" fill="{PLACA}"/>'
           f'<text x="50" y="50" dy=".35em" text-anchor="middle" font-family="Raleway" '
           f'font-weight="900" font-size="38" fill="{NAVY}">{iniciales}</text></svg>')
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")


# --------------------------------------------------------------------------- #
# Iconos de contacto (placa redondeada de 14.2 pt, glifo en azul marino)
# --------------------------------------------------------------------------- #
_GLIFOS = {
    "ubicacion": '<path d="M7.1 3.2a2.6 2.6 0 0 0-2.6 2.6c0 2 2.6 5.4 2.6 5.4s2.6-3.4 '
                 '2.6-5.4a2.6 2.6 0 0 0-2.6-2.6zm0 3.6a1.05 1.05 0 1 1 0-2.1 1.05 1.05 '
                 '0 0 1 0 2.1z"/>',
    "email": '<path d="M3.3 4.6h7.6c.3 0 .5.2.5.5v4.1c0 .3-.2.5-.5.5H3.3a.5.5 0 0 '
             '1-.5-.5V5.1c0-.3.2-.5.5-.5zm.5 1.1 3.3 2.3 3.3-2.3H3.8z"/>',
    "telefono": '<path d="M5.1 3.5c.3 0 .5.2.6.4l.6 1.4c.1.3 0 .6-.2.8l-.6.5c.5 1 1.3 '
                '1.8 2.3 2.3l.5-.6c.2-.2.5-.3.8-.2l1.4.6c.2.1.4.3.4.6v1.3c0 .4-.3.7-.7.7'
                'A7.2 7.2 0 0 1 3.1 4.2c0-.4.3-.7.7-.7h1.3z"/>',
    "linkedin": '<path d="M4.3 5.6h1.3v5H4.3v-5zm.65-2.1a.78.78 0 1 1 0 1.55.78.78 0 0 '
                '1 0-1.55zM6.6 5.6h1.25v.68h.02c.17-.32.6-.68 1.24-.68 1.32 0 1.57.87 '
                '1.57 2v2.99H9.4V8.1c0-.57-.01-1.3-.79-1.3-.8 0-.92.62-.92 1.26v2.54H6.6'
                'v-5z"/>',
    "web": f'<g fill="none" stroke="{PLACA}" stroke-width=".62">'
           '<rect x="1.2" y="2.9" width="11.8" height="8.4" rx="1"/>'
           '<path d="M1.2 5.3h11.8"/></g>'
           f'<g fill="{PLACA}">'
           '<circle cx="2.5" cy="4.1" r=".42"/><circle cx="3.9" cy="4.1" r=".42"/>'
           '<circle cx="5.3" cy="4.1" r=".42"/></g>'
           '<text x="7.1" y="9.6" text-anchor="middle" font-family="Montserrat" '
           f'font-weight="700" font-size="3.6" fill="{PLACA}">WWW</text>',
    "github": '<g transform="translate(1.6 1.6) scale(0.458)">'
              '<path d="M12 .5C5.37.5 0 5.87 0 12.5c0 5.3 3.44 9.8 8.2 11.39.6.11.82-.26.82-.58 0-.29-.01-1.05-.02-2.06-3.34.73-4.04-1.61-4.04-1.61-.55-1.39-1.34-1.76-1.34-1.76-1.09-.75.08-.73.08-.73 1.21.09 1.84 1.24 1.84 1.24 1.07 1.84 2.81 1.31 3.5 1 .11-.78.42-1.31.76-1.61-2.67-.3-5.47-1.33-5.47-5.93 0-1.31.47-2.38 1.24-3.22-.13-.3-.54-1.52.12-3.18 0 0 1.01-.32 3.3 1.23a11.5 11.5 0 0 1 6 0c2.29-1.55 3.3-1.23 3.3-1.23.66 1.66.25 2.88.12 3.18.77.84 1.24 1.91 1.24 3.22 0 4.61-2.8 5.63-5.48 5.92.43.37.81 1.1.81 2.22 0 1.6-.01 2.89-.01 3.29 0 .32.21.7.83.58A12.01 12.01 0 0 0 24 12.5C24 5.87 18.63.5 12 .5z"/>'
              '</g>',
}


def icono(nombre: str) -> Markup:
    glifo = _GLIFOS.get(nombre)
    if not glifo:
        return Markup("")
    if nombre == "web":
        # el del original va sin placa: solo el contorno en color claro
        placa, tinta = "", PLACA
    elif nombre == "github":
        placa, tinta = f'<circle cx="7.1" cy="7.1" r="7.1" fill="{PLACA}"/>', NAVY
    else:
        placa = f'<rect x="0" y="0" width="14.2" height="14.2" rx="3.2" fill="{PLACA}"/>'
        tinta = NAVY
    return Markup(
        f'<svg width="14.2pt" height="14.2pt" viewBox="0 0 14.2 14.2" '
        f'xmlns="http://www.w3.org/2000/svg">{placa}'
        f'<g fill="{tinta}">{glifo}</g></svg>'
    )


# --------------------------------------------------------------------------- #
# Anillos de habilidades personales
# --------------------------------------------------------------------------- #
def anillo_svg(pct: float) -> Markup:
    """Anillo de 19.8 pt de diámetro y 3.9 pt de grosor, como los de Canva.

    El tramo claro arranca arriba y avanza en sentido horario; el resto queda
    en el color oscuro, igual que en el original.
    """
    try:
        pct = max(0.0, min(100.0, float(pct)))
    except (TypeError, ValueError):
        pct = 100.0
    r = 7.95                       # radio del eje del trazo
    circ = 2 * math.pi * r
    claro = circ * pct / 100.0
    return Markup(
        f'<svg width="19.8pt" height="19.8pt" viewBox="0 0 19.8 19.8" '
        f'xmlns="http://www.w3.org/2000/svg">'
        f'<circle cx="9.9" cy="9.9" r="{r}" fill="none" stroke="{ANILLO_OSCURO}" '
        f'stroke-width="3.9"/>'
        f'<circle cx="9.9" cy="9.9" r="{r}" fill="none" stroke="{ANILLO_CLARO}" '
        f'stroke-width="3.9" stroke-dasharray="{claro:.3f} {circ - claro:.3f}" '
        f'transform="rotate(-90 9.9 9.9)"/>'
        f'</svg>'
    )


def anillos(cv: dict, base: dict | None = None) -> list[dict]:
    """Las cuatro habilidades personales con nivel declarado, en el orden que
    haya dejado la adaptación. Si una no tiene nivel en el CV base, no se pinta:
    no se inventa un porcentaje."""
    niveles = {str(k).strip().lower(): v
               for k, v in ((base or {}).get("habilidades_nivel") or {}).items()}
    if not niveles:
        return []
    hab = cv.get("habilidades") or {}
    if isinstance(hab, dict):
        candidatas = [h for grupo in hab.values() for h in (grupo or [])]
    else:
        candidatas = list(hab)
    salida, vistas = [], set()
    for h in candidatas:
        nombre = h.get("nombre", "") if isinstance(h, dict) else str(h)
        clave = nombre.strip().lower()
        if clave in niveles and clave not in vistas:
            vistas.add(clave)
            salida.append({"nombre": nombre, "pct": niveles[clave]})
        if len(salida) == 4:
            break
    return salida


# --------------------------------------------------------------------------- #
# Habilidades del lateral: una línea por grupo, con los términos reordenados
# --------------------------------------------------------------------------- #
ETIQUETA_GRUPO = {"tecnicas": "Técnicas", "blandas": "Personales",
                  "herramientas": "Herramientas", "idiomas": "Idiomas",
                  "otras": "Otras"}


def habilidades_lineas(cv: dict) -> list[str]:
    """Una habilidad por viñeta, como en el CV original de Canva.

    Antes se agrupaban en un párrafo por grupo ("Técnicas: a, b, c."); salían
    dos ladrillos de texto que dejaban medio bloque azul vacío. Ahora cada
    habilidad es su propia línea y `caja_habilidades()` calcula el cuerpo y la
    separación para que llenen el rectángulo entero.
    """
    hab = cv.get("habilidades") or {}

    def texto(h):
        return (h.get("nombre", "") if isinstance(h, dict) else str(h)).strip()

    if isinstance(hab, dict):
        items = [texto(h) for grupo in hab.values() for h in (grupo or [])]
    else:
        items = [texto(h) for h in hab]

    salida, vistas = [], set()
    for t in items:
        if t and t.lower() not in vistas:
            vistas.add(t.lower())
            salida.append(t[:1].upper() + t[1:])
    return salida


# --------------------------------------------------------------------------- #
# Encaje del bloque azul de habilidades
# --------------------------------------------------------------------------- #
# Medidas del lateral (mismas que el CSS de la plantilla, en puntos).
LATERAL_ALTO = 842.25
LATERAL_PAD_TOP = 59.5
LATERAL_PAD_BOT = 30.0
LATERAL_ANCHO_UTIL = 158.7      # 210.7 de barra - 26 + 26 de margen
LATERAL_GAP = 20.0              # aire entre bloques del lateral
FOTO_ALTO = 109.6
H2_ALTO = 15.6                  # 14.12pt de cuerpo x 1.1 de interlineado
PERFIL_LH = 12.75
PERFIL_MARGEN = 7.1
CONTACTO_ANCHO = 132.7          # 158.7 de bloque - 26 de sangría del icono
CONTACTO_LH = 14.2
CONTACTO_SEP = 8.8
HAB_SANGRIA = 9.3
HAB_TITULO = H2_ALTO + 9.8      # alto del "HABILIDADES" + margen del ul
HAB_FS_MAX = 10.6
HAB_FS_MIN = 7.0
HAB_GAP_MIN = 0.55              # separación mínima entre viñetas, en cuerpos
HAB_GAP_MAX = 1.6               # separación máxima; más que esto se desmadra
HAB_GAP_ATS = 1.0               # tope real (27/10): por encima, los ATS parten la lista
FACTOR_CHAR = 0.52              # ancho medio de carácter en Montserrat Light
ANILLO_ALTO = 19.8 + 5.5 + 9.0  # svg del anillo + margen + etiqueta
MARGEN_SEGURIDAD = 30.0        # holgura frente a errores de la estimación
ANILLO_GAP = 9.0                # row-gap entre las dos filas de anillos


def _lineas_que_ocupa(texto: str, fs: float, ancho: float) -> int:
    """Cuántas líneas ocupa un texto. Estimación por ancho medio de carácter."""
    tope = max(6, int(ancho / (fs * FACTOR_CHAR)))
    n, actual = 1, 0
    for palabra in str(texto).split():
        largo = len(palabra)
        if actual == 0:
            actual = largo
        elif actual + 1 + largo <= tope:
            actual += 1 + largo
        else:
            n += 1
            actual = largo
    return n


def _alto_perfil(cv: dict) -> float:
    """Alto del bloque de perfil: título + el párrafo, que crece con la oferta."""
    texto = str(cv.get("perfil") or "").strip()
    if not texto:
        return 0.0
    filas = _lineas_que_ocupa(texto, 9.56, LATERAL_ANCHO_UTIL)
    return H2_ALTO + PERFIL_MARGEN + filas * PERFIL_LH


def _alto_contacto(p: dict) -> float:
    """Alto real del bloque de contacto (la dirección suele partirse en dos)."""
    filas = 0
    n = 0
    for clave in ("ubicacion", "email", "telefono", "linkedin", "web", "github"):
        valor = str((p or {}).get(clave) or "").strip()
        if clave == "linkedin":
            from .enlaces import linkedin_texto
            valor = linkedin_texto(valor)
        if not valor:
            continue
        filas += _lineas_que_ocupa(valor, 11.09, CONTACTO_ANCHO)
        n += 1
    if not n:
        return 0.0
    return H2_ALTO + 11.8 + filas * CONTACTO_LH + (n - 1) * CONTACTO_SEP


def _alto_anillos(cv: dict, base: dict | None) -> float:
    """Alto que se comen los anillos al pie del lateral, gap incluido.

    Van debajo de las habilidades y con `flex: none`, así que el hueco real de
    la lista es el que queda tras descontarlos. Sin esto la lista larga se
    desbordaba y pisaba los anillos."""
    n = len(anillos(cv, base))
    if not n:
        return 0.0
    filas = math.ceil(n / 2)
    return filas * ANILLO_ALTO + (filas - 1) * ANILLO_GAP + LATERAL_GAP


def caja_habilidades(cv: dict, base: dict | None = None) -> dict:
    """Dimensiona las habilidades para que llenen el bloque azul de lado a lado.

    El lateral es una columna flexible: foto, perfil, contacto y habilidades.
    Los tres primeros ocupan lo que ocupan según la oferta; lo que sobra hasta
    el pie de la página es para las habilidades. Aquí se calcula ese hueco y se
    elige el cuerpo de letra más grande que quepa (hasta 10.6pt, el del bloque
    de contacto), de forma que la lista no quede como una tira fina y perdida
    en medio del azul. El reparto vertical fino lo hace el CSS con
    `justify-content: space-between`, así que las viñetas salen a intervalos
    iguales y el bloque queda simétrico arriba y abajo.
    """
    lineas = habilidades_lineas(cv)
    caja = {"lineas": lineas, "fs": 8.52, "lh": 10.65,
            "reparto": "space-between", "gap": 0.0}
    if not lineas:
        return caja

    ocupado = (FOTO_ALTO + _alto_perfil(cv)
               + _alto_contacto(cv.get("personal") or {}) + HAB_TITULO
               + _alto_anillos(cv, base))
    # MARGEN_SEGURIDAD: la estimación de líneas es aproximada; con listas
    # largas (12-14 habilidades) un error de una línea empujaba la última
    # viñeta a la página 2.
    disponible = (LATERAL_ALTO - LATERAL_PAD_TOP - LATERAL_PAD_BOT
                  - ocupado - 3 * LATERAL_GAP - MARGEN_SEGURIDAD)
    if disponible <= 20:
        return caja

    ancho = LATERAL_ANCHO_UTIL - HAB_SANGRIA
    while lineas:
        n = len(lineas)
        fs = HAB_FS_MAX
        while fs >= HAB_FS_MIN:
            filas = sum(_lineas_que_ocupa(t, fs, ancho) for t in lineas)
            alto_texto = filas * fs * 1.25
            if alto_texto + (n - 1) * fs * HAB_GAP_MIN <= disponible:
                # con la lista larga el hueco que sobra es poco y se reparte
                # entre viñetas (lo hace el CSS, que mide de verdad). Con la
                # lista corta ese reparto abriría zanjas: se topa la separación
                # y la lista se centra, que queda simétrica igualmente.
                sobra = (disponible - alto_texto) / (n - 1) if n > 1 else 0.0
                # 27/10 (ATS): con 'space-between' o 'center' las viñetas
                # quedaban sueltas por el lateral y pdftotext/los ATS las
                # leían intercaladas con FORMACIÓN ("CFGS … / Infraestructura
                # cloud / LA SALLE GRACIA"). Medido: con el hueco entre
                # viñetas <= 1.0 cuerpos la lista se lee de un tirón, justo
                # tras "HABILIDADES". Por eso va arriba y con el hueco topado.
                caja.update(reparto="flex-start",
                            gap=round(min(max(sobra, fs * HAB_GAP_MIN),
                                          fs * HAB_GAP_ATS), 2))
                caja.update(lineas=lineas, fs=round(fs, 2),
                            lh=round(fs * 1.25, 2))
                return caja
            fs = round(fs - 0.1, 2)
        lineas = lineas[:-1]        # no cabe ni al mínimo: cae la menos relevante
    return caja


# --------------------------------------------------------------------------- #
# Idiomas y certificaciones
# --------------------------------------------------------------------------- #
def idiomas_con_barra(cv: dict, base: dict | None = None) -> list[dict]:
    """Añade a cada idioma el % de la barra. Sale de cv_base (nivel_pct)."""
    # 8/11: cv tailor / cv render no pasan el base y el inglés «Intermedio»
    # salía con la barra llena (100 % por defecto). Se lee aquí si falta.
    if not base:
        try:
            import yaml
            from .config import CV_BASE
            base = yaml.safe_load(CV_BASE.read_text(encoding="utf-8")) or {}
        except Exception:
            base = {}
    pcts = {}
    for i in (base or {}).get("idiomas") or []:
        if isinstance(i, dict) and i.get("nivel_pct") is not None:
            pcts[str(i.get("idioma", "")).strip().lower()] = i["nivel_pct"]
    salida = []
    for i in cv.get("idiomas") or []:
        d = dict(i) if isinstance(i, dict) else {"idioma": str(i)}
        if d.get("pct") is None:
            d["pct"] = pcts.get(str(d.get("idioma", "")).strip().lower(), 100)
        salida.append(d)
    return salida


def _mes(fecha: str) -> str:
    """'2026-03' -> '03/2026'."""
    f = str(fecha or "").strip()
    if not f:
        return ""
    partes = f.split("-")
    try:
        anio = int(partes[0])
        mes = int(partes[1]) if len(partes) > 1 else 0
    except ValueError:
        return f
    return f"{mes:02d}/{anio}" if 1 <= mes <= 12 else str(anio)


def cert_fecha(c: dict) -> str:
    """'03/2026 · Exp. 03/2031' o 'En curso'.

    MM/AAAA, no 'Mar.2026': un lector de texto simple (pdftotext, un ATS) leía
    aquí un formato de fecha distinto al de experiencia/formación (MM/AAAA),
    detectado como inconsistencia por un comprobador ATS externo.
    """
    if str(c.get("estado", "")).strip().lower() in ("en curso", "cursando"):
        return "En curso"
    desde = _mes(c.get("fecha"))
    hasta = _mes(c.get("caducidad"))
    if desde and hasta:
        return f"{desde} · Exp. {hasta}"
    return desde or hasta or ""


def nombre_partido(nombre: str) -> tuple[str, str]:
    """'Laura Gómez Ferrer' -> ('LAURA', 'GÓMEZ FERRER'), como en la cabecera."""
    partes = (nombre or "").split()
    if len(partes) <= 1:
        return (nombre or "").upper(), ""
    return partes[0].upper(), " ".join(partes[1:]).upper()


# --------------------------------------------------------------------------- #
# Ajuste de la página de certificaciones
# --------------------------------------------------------------------------- #
# Medidas del original: cada certificación de una línea ocupa 58.1 pt, y una
# línea de más del nombre suma 15 pt. El Canva original tenía 12; si hay más, se
# recorta el aire entre ellas lo justo para que no salte a una tercera página.
CERT_PADDING = 10.7      # aire sobre cada certificación
CERT_FIJO = 33.2         # nombre(15) + emisor(4.5+11) + fecha(4.6-10.5 ...)
CERT_PRIMERA = 107.0     # y de la primera certificación en el original
CERT_MARGEN_PIE = 22.0
ANCHO_CERT = 352.6       # pt de ancho útil de la columna
CHARS_LINEA = 66         # nombres más largos que esto parten en dos líneas


def cert_padding(cv: dict) -> float:
    certs = cv.get("certificaciones") or []
    if not certs:
        return CERT_PADDING
    lineas = sum(max(1, -(-len(str(c.get("nombre", ""))) // CHARS_LINEA))
                 for c in certs)
    alto = len(certs) * (CERT_PADDING + CERT_FIJO + 15) + (lineas - len(certs)) * 15
    disponible = 842.25 - CERT_PRIMERA - CERT_MARGEN_PIE
    if alto <= disponible:
        return CERT_PADDING
    recorte = (alto - disponible) / len(certs)
    return round(max(2.0, CERT_PADDING - recorte), 2)

# --- EL AIRE DE LA PAGINA 1 (29/09/2026) ------------------------------------
# Al entrar un tercer estudio (un máster), FORMACION creció ~50 pt y el bloque de
# idiomas (que lleva `break-inside: avoid`) ya no cabía en la primera hoja: el
# CV pasaba de 2 a 3 páginas y la segunda quedaba con tres líneas de idiomas.
# El requisito era claro: "que quede bien encuadrado, que no se genere una página
# nueva". Misma idea que `cert_padding`: en vez de quitarle contenido al CV, se
# le quita AIRE a la columna principal, y solo cuando hace falta.
#
# "Cuando hace falta" = tres o más estudios en FORMACION (con dos, el reparto
# original de Canva cabe y no se toca nada, así que el CV publicado hasta hoy
# sale idéntico).
AIRE_HOLGADO = {
    "experiencia": 30.0, "trabajo1": 10.9, "trabajo": 13.0, "bullets": 4.5,
    "formacion": 16.0, "estudio1": 7.0, "estudio": 10.0,
    "idiomas": 18.0, "idioma": 12.0,
}
AIRE_APRETADO = {
    "experiencia": 22.0, "trabajo1": 7.5, "trabajo": 9.0, "bullets": 3.0,
    "formacion": 11.0, "estudio1": 5.0, "estudio": 7.0,
    "idiomas": 12.0, "idioma": 10.0,
}


def aire_pagina1(cv: dict) -> dict:
    """Separaciones verticales de la columna principal de la hoja 1."""
    estudios = len(cv.get("formacion") or [])
    return dict(AIRE_APRETADO if estudios >= 3 else AIRE_HOLGADO)
