"""Búsqueda y puntuación de ofertas (portado de cv-solicitudes, 29/10/2026).

Reutiliza lo que ya existe en cv-autopilot, sin duplicarlo:
  * IA -> ai.preguntar_json (el motor configurado), nada de claves aquí.
  * CV -> data/cv_base.yaml (no el PDF).
  * Generar CV + carta -> tailor.analizar_oferta / tailor.adaptar / render.render.
  * Registro -> apply.crear / apply.submit_manual (applications.db).

Aquí solo hay: fuentes públicas de ofertas (sin login), tabla `ofertas` en
data/ofertas.db, puntuación y el puente a generar/marcar enviada.
NUNCA envía nada por correo: el envío real es siempre manual.
"""
from __future__ import annotations

import concurrent.futures as _cf
import datetime as _dt
import hashlib
import html
import json
import re
import sqlite3
import urllib.parse
import urllib.request

import yaml

from . import ai, apply as ap, render, tailor
from .config import CV_BASE, DATA, EJEMPLO, OFERTAS, SALIDAS, env, log, slug

DB = DATA / "ofertas.db"
UA = "Mozilla/5.0 (cv-autopilot; uso personal)"
UMBRAL = 60
KW_DEFECTO = ["cloud", "devops", "python", "soporte it", "sistemas"]
UBIC_DEFECTO = env("CV_UBICACION", "Madrid")
MARCAS = ("nueva", "vista", "descartada", "favorita", "cv_generado", "enviada")
REMOTO = re.compile(r"remote|remoto|anywhere|worldwide|europe|emea|spain|españa|espana|global|^$", re.I)


# --------------------------------------------------------------------------- #
# BD
# --------------------------------------------------------------------------- #
def db() -> sqlite3.Connection:
    c = sqlite3.connect(str(DB))
    c.row_factory = sqlite3.Row
    c.executescript("""
    CREATE TABLE IF NOT EXISTS ofertas(
      id TEXT PRIMARY KEY, fuente TEXT, titulo TEXT, empresa TEXT, ubicacion TEXT,
      url TEXT, descripcion TEXT, email_contacto TEXT, puntuacion INTEGER,
      motivo TEXT, motor TEXT, ref TEXT, cand_id INTEGER, busqueda TEXT,
      creada TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS busquedas(
      id INTEGER PRIMARY KEY AUTOINCREMENT, palabras TEXT, ubicacion TEXT,
      fecha TEXT DEFAULT CURRENT_TIMESTAMP, encontradas INTEGER DEFAULT 0, nuevas INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS oferta_busqueda(
      oferta_id TEXT, busqueda_id INTEGER, PRIMARY KEY(oferta_id, busqueda_id));
    """)
    cols = {r[1] for r in c.execute("PRAGMA table_info(ofertas)")}
    if "marca" not in cols:  # estado por oferta: nueva/vista/descartada/favorita/cv_generado/enviada
        c.execute("ALTER TABLE ofertas ADD COLUMN marca TEXT DEFAULT 'nueva'")
        c.execute("UPDATE ofertas SET marca='cv_generado' WHERE cand_id IS NOT NULL")
        # migración: las búsquedas antiguas (texto en ofertas.busqueda) pasan al historial
        for (b, n, f) in c.execute("SELECT busqueda, COUNT(*), MIN(creada) FROM ofertas WHERE busqueda IS NOT NULL GROUP BY busqueda").fetchall():
            kw, _, ub = b.partition(" @ ")
            cur = c.execute("INSERT INTO busquedas(palabras,ubicacion,fecha,encontradas,nuevas) VALUES(?,?,?,?,?)", (kw, ub, f, n, n))
            c.execute("INSERT OR IGNORE INTO oferta_busqueda SELECT id, ? FROM ofertas WHERE busqueda=?", (cur.lastrowid, b))
        c.commit()
    return c


# --------------------------------------------------------------------------- #
# Fuentes públicas (sin login ni scraping de LinkedIn)
# --------------------------------------------------------------------------- #
def _get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read().decode("utf-8", "replace")


def _limpio(h: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h or ""))).strip()


_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_BASURA = re.compile(r"^(no-?reply|donotreply|noreply)@|\.(png|jpg|gif)$", re.I)


def _oferta(fuente, titulo, empresa, ubic, url, desc) -> dict:
    desc = tailor.limpiar_texto_oferta(_limpio(desc))
    titulo = tailor.limpiar_texto_oferta(titulo or "")
    mails = [m for m in _EMAIL.findall(desc) if not _BASURA.search(m)]
    oid = hashlib.sha1((url or (titulo + empresa)).encode()).hexdigest()[:12]
    return dict(id=oid, fuente=fuente, titulo=titulo or "", empresa=empresa or "",
                ubicacion=ubic or "", url=url or "", descripcion=desc[:6000],
                email_contacto=mails[0] if mails else None)


_CACHE: dict[str, list] = {}  # listas completas (arbeitnow/remoteok) una vez por búsqueda


def _lista(clave: str, url: str):
    if clave not in _CACHE:
        _CACHE[clave] = json.loads(_get(url))
    return _CACHE[clave]


def f_remotive(kw):
    d = json.loads(_get("https://remotive.com/api/remote-jobs?limit=40&search=" + urllib.parse.quote(kw)))
    return [_oferta("remotive", j["title"], j["company_name"], j.get("candidate_required_location", ""), j["url"], j["description"]) for j in d["jobs"]]


def f_arbeitnow(kw):
    d = _lista("arbeitnow", "https://www.arbeitnow.com/api/job-board-api")["data"]
    k = kw.lower()
    # 8/11: antes casaba con cualquier palabra de la descripción ("it support"
    # dentro de "it supports"): ahora solo título o etiquetas, palabra entera.
    pat = re.compile(rf"(?<!\w){re.escape(k)}(?!\w)")
    return [_oferta("arbeitnow", j["title"], j["company_name"], j.get("location", ""), j["url"], j["description"])
            for j in d if pat.search((j["title"] + " " + " ".join(j.get("tags") or [])).lower())]


def f_remoteok(kw):
    d = _lista("remoteok", "https://remoteok.com/api")[1:]
    k = kw.lower()
    return [_oferta("remoteok", j["position"], j["company"], j.get("location") or "Remote", j["url"], j["description"])
            for j in d if k in (j["position"] + " " + " ".join(j.get("tags", []))).lower()]


def f_jobicy(kw):
    if len(kw.strip()) < 3:  # 8/11: jobicy da 400 con etiquetas de 1-2 letras ("ia")
        return []
    d = json.loads(_get("https://jobicy.com/api/v2/remote-jobs?count=30&tag=" + urllib.parse.quote(kw)))
    return [_oferta("jobicy", j["jobTitle"], j["companyName"], j.get("jobGeo", ""), j["url"], j["jobDescription"]) for j in d.get("jobs", [])]


FUENTES = dict(remotive=f_remotive, arbeitnow=f_arbeitnow, remoteok=f_remoteok, jobicy=f_jobicy)


# --------------------------------------------------------------------------- #
# 8/11: Tecnoempleo (portal IT de España) + filtro de encaje
# --------------------------------------------------------------------------- #
# Las fuentes de arriba son de remoto internacional: casi nada era local ni
# junior. Tecnoempleo no pide cuenta ni clave, tiene búsqueda por provincia
# y cada oferta trae un JobPosting estándar (schema.org), que no depende del
# diseño de la web.
import unicodedata as _ud

_UBIC_ACTUAL = {"v": UBIC_DEFECTO}
_TE = "https://www.tecnoempleo.com"
_TE_LINK = re.compile(r'href="(https://www\.tecnoempleo\.com/[a-z0-9-]+/[a-z0-9-]+/rf-[0-9a-f]{20})"')
_LDJSON = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)


def _slug_te(s: str) -> str:
    s = _ud.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def _te_ficha(url: str) -> dict | None:
    h = _get(url)
    for m in _LDJSON.finditer(h):
        try:
            d = json.loads(m.group(1))
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("@type") != "JobPosting":
            continue
        org = d.get("hiringOrganization") or {}
        locs = d.get("jobLocation") or []
        locs = locs if isinstance(locs, list) else [locs]
        sitios = []
        for l in locs:
            a = (l or {}).get("address") or {}
            sitios.append(a.get("addressLocality") or a.get("addressRegion") or "")
        ubic = ", ".join(dict.fromkeys(x.strip() for x in sitios if x and x.strip()))
        if str(d.get("jobLocationType", "")).upper() == "TELECOMMUTE":
            ubic = (ubic + " (remoto)").strip()
        return _oferta("tecnoempleo", d.get("title", ""), org.get("name", "") if isinstance(org, dict) else str(org),
                       ubic or _UBIC_ACTUAL["v"], url, d.get("description", ""))
    return None


def f_tecnoempleo(kw):
    ubic = _slug_te(_UBIC_ACTUAL["v"]) or _slug_te(UBIC_DEFECTO)
    links = []
    for zona in (ubic, "teletrabajo"):
        try:
            h = _get(f"{_TE}/ofertas-trabajo/{zona}/{_slug_te(kw)}")
        except Exception:  # noqa: BLE001  (una zona caída no tumba la otra)
            continue
        for u in _TE_LINK.findall(h):
            if u not in links:
                links.append(u)
    links = links[:30]
    out = []
    with _cf.ThreadPoolExecutor(4) as ex:
        for o in ex.map(lambda u: _seguro(_te_ficha, u), links):
            if o:
                out.append(o)
    return out


def _seguro(fn, *a):
    try:
        return fn(*a)
    except Exception:  # noqa: BLE001
        return None


FUENTES = dict(tecnoempleo=f_tecnoempleo, **FUENTES)


# --------------------------------------------------------------------------- #
# Fuente de DEMO: ofertas inventadas de ejemplo/ofertas_demo.json (sin red)
# --------------------------------------------------------------------------- #
def f_demo(kw):
    lista = json.loads((EJEMPLO / "ofertas_demo.json").read_text(encoding="utf-8"))
    k = norm_kw(kw)
    return [_oferta("demo", j["titulo"], j["empresa"], j["ubicacion"], j["url"], j["descripcion"])
            for j in lista if k in norm_kw(j["titulo"] + " " + j["descripcion"])]


def norm_kw(s: str) -> str:
    import unicodedata
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()


FUENTES["demo"] = f_demo


def fuentes_por_defecto() -> list[str]:
    """CV_OFERTAS_FUENTES manda; si no, demo en modo demo y las públicas si hay IA."""
    elegidas = [x.strip() for x in env("CV_OFERTAS_FUENTES").split(",") if x.strip() in FUENTES]
    if elegidas:
        return elegidas
    return ["demo"] if ai.es_demo() else [n for n in FUENTES if n != "demo"]

# Filtro de encaje: fuera lo que no es de su perfil (ventas, redacción…) y lo
# senior. Se aplica al guardar; se cuenta lo descartado para que se vea.
_NO_TECNICO = re.compile(
    r"\b(sales|account (executive|manager)|ventas|comercial|copywriter|writer|redactor|"
    r"marketing|seo|recruit|reclutador|talent (acquisition|scientist)|property|inmobiliari|"
    r"nurse|enfermer|teacher|profesor|tutor|designer|diseñador|ux|ui designer|"
    r"customer success|business development|abm|legal|lawyer|abogad|accountant|contable|"
    r"finance|financ|hr |human resources|recursos humanos|office assistant|"
    r"medical|clinical|médic|doctor|translator|traductor|video editor|social media)\b", re.I)
_SENIOR = re.compile(r"\b(senior|sr\.?|staff|principal|lead|head|director|manager|vp|chief|"
                     r"architect|arquitect[oa]|jefe|responsable de equipo|expert[oa]?|"
                     r"responsable (del? )?(departamento|área|area))\b", re.I)


def _relevante(o: dict) -> tuple[bool, str]:
    t = o.get("titulo") or ""
    if _NO_TECNICO.search(t):
        return False, "no técnico"
    if _SENIOR.search(t):
        return False, "senior"
    return True, ""


# Adzuna (España) necesita clave gratuita: con CV_ADZUNA_APP_ID y
# CV_ADZUNA_APP_KEY en el entorno se activa sola.
def _adzuna_activa() -> bool:
    return bool(env("CV_ADZUNA_APP_ID") and env("CV_ADZUNA_APP_KEY"))


def f_adzuna(kw, ubic):
    q = urllib.parse.urlencode(dict(app_id=env("CV_ADZUNA_APP_ID"), app_key=env("CV_ADZUNA_APP_KEY"),
                                    what=kw, where=ubic, results_per_page=30))
    d = json.loads(_get(f"https://api.adzuna.com/v1/api/jobs/es/search/1?{q}"))
    return [_oferta("adzuna", j["title"], j["company"]["display_name"], j["location"]["display_name"], j["redirect_url"], j["description"]) for j in d["results"]]


def enlaces_portales(kw: str, ubic: str) -> dict:
    """Solo ENLACES a buscadores que bloquean bots: se abren a mano."""
    return {
        "LinkedIn": "https://www.linkedin.com/jobs/search/?" + urllib.parse.urlencode(dict(keywords=kw, location=ubic)),
        "InfoJobs": "https://www.infojobs.net/jobsearch/search-results/list.xhtml?" + urllib.parse.urlencode(dict(keyword=kw, provinceIds="", normalizedJobTitleIds="")),
        "Indeed": "https://es.indeed.com/jobs?" + urllib.parse.urlencode(dict(q=kw, l=ubic)),
    }


def _encaja_ubic(o: dict, ubic: str) -> bool:
    u = (o["ubicacion"] or "")
    return bool(REMOTO.search(u)) or (ubic and ubic.lower() in u.lower())


def buscar(palabras: list[str] | None = None, ubicacion: str = UBIC_DEFECTO,
           fuentes: list[str] | None = None, maximo: int = 40) -> dict:
    """Busca, guarda las nuevas y devuelve {nuevas, total, ofertas, fallos, enlaces}."""
    _CACHE.clear()
    ubicacion = (ubicacion or "").strip() or UBIC_DEFECTO
    _UBIC_ACTUAL["v"] = ubicacion
    kws = [k.strip() for k in (palabras or KW_DEFECTO) if k.strip()]
    nombres = [n for n in (fuentes or fuentes_por_defecto()) if n in FUENTES]
    tareas = [(n, kw) for n in nombres for kw in kws]
    fallos, vistas, encontradas = [], set(), []

    def uno(t):
        n, kw = t
        try:
            return n, kw, FUENTES[n](kw), None
        except Exception as e:  # noqa: BLE001
            return n, kw, [], str(e)[:120]

    # Las listas completas se descargan una vez antes de paralelizar.
    for n, url in (("arbeitnow", "https://www.arbeitnow.com/api/job-board-api"), ("remoteok", "https://remoteok.com/api")):
        if n in nombres:
            try:
                _lista(n, url)
            except Exception as e:  # noqa: BLE001
                fallos.append(f"{n}: {str(e)[:100]}")
                nombres = [x for x in nombres if x != n]
    tareas = [(n, kw) for n, kw in tareas if n in nombres]
    if _adzuna_activa() and "demo" not in nombres:
        for kw in kws:
            try:
                encontradas += f_adzuna(kw, ubicacion)
            except Exception as e:  # noqa: BLE001
                fallos.append(f"adzuna: {str(e)[:100]}")
    with _cf.ThreadPoolExecutor(6) as ex:
        for n, kw, res, err in ex.map(uno, tareas):
            if err:
                fallos.append(f"{n}/{kw}: {err}")
            encontradas += res

    con = db()
    nuevas, salida, descartadas = 0, [], {}
    busq = f"{', '.join(kws)} @ {ubicacion}"
    bid = con.execute("INSERT INTO busquedas(palabras,ubicacion) VALUES(?,?)", (", ".join(kws), ubicacion)).lastrowid
    con.commit()  # la búsqueda queda anotada aunque algo falle después
    for o in encontradas:
        if o["id"] in vistas or not _encaja_ubic(o, ubicacion):
            continue
        ok, porque = _relevante(o)
        if not ok:
            vistas.add(o["id"])
            descartadas[porque] = descartadas.get(porque, 0) + 1
            continue
        vistas.add(o["id"])
        cur = con.execute(
            "INSERT OR IGNORE INTO ofertas(id,fuente,titulo,empresa,ubicacion,url,descripcion,email_contacto,busqueda) "
            "VALUES(:id,:fuente,:titulo,:empresa,:ubicacion,:url,:descripcion,:email_contacto,:b)", {**o, "b": busq})
        nuevas += cur.rowcount
        if not cur.rowcount:  # ya guardada: refresca datos de la oferta, NUNCA puntuacion/marca/cand_id
            con.execute("UPDATE ofertas SET titulo=:titulo, empresa=:empresa, ubicacion=:ubicacion, url=:url, "
                        "descripcion=:descripcion, email_contacto=COALESCE(:email_contacto,email_contacto) WHERE id=:id", o)
        con.execute("INSERT OR IGNORE INTO oferta_busqueda(oferta_id,busqueda_id) VALUES(?,?)", (o["id"], bid))
        salida.append(o["id"])
    con.execute("UPDATE busquedas SET encontradas=?, nuevas=? WHERE id=?", (len(salida), nuevas, bid))
    con.commit()
    # el máximo se aplica a lo que se devuelve (la BD guarda todo)
    ids = salida[:maximo]
    # Tecnoempleo primero: es la única fuente local (las demás son de remoto)
    ids = sorted(ids, key=lambda i: 0 if i in _ids_fuente(con, "tecnoempleo", ids) else 1)
    return {"busqueda_id": bid, "nuevas": nuevas, "encontradas": len(salida), "ids": ids,
            "descartadas": descartadas,
            "ofertas": [ficha(i) for i in ids], "fallos": fallos,
            "enlaces": enlaces_portales(kws[0] if kws else "", ubicacion)}


# --------------------------------------------------------------------------- #
# Puntuación
# --------------------------------------------------------------------------- #
def cv_resumen() -> str:
    """El CV base (yaml) como texto compacto para el prompt de puntuación."""
    b = yaml.safe_load(CV_BASE.read_text(encoding="utf-8")) or {}
    p = b.get("personal") or {}
    L = [f"{p.get('nombre', '')} - {p.get('titular', '')}", b.get("perfil", "")]
    for e in b.get("experiencia") or []:
        L.append(f"- {e.get('puesto')} en {e.get('empresa')} ({e.get('fechas_texto')}): "
                 + " ".join(e.get("bullets") or []) + " Tec: " + ", ".join(e.get("tecnologias") or []))
    for f in b.get("formacion") or []:
        L.append("- Formación: " + " ".join(str(v) for v in f.values() if isinstance(v, str)))
    certs = []
    for c in b.get("certificaciones") or []:
        n = c.get("nombre") if isinstance(c, dict) else str(c)
        en_curso = isinstance(c, dict) and "curso" in str(c.get("estado", "")).lower()
        certs.append(f"{n}{' (EN CURSO)' if en_curso else ''}")
    L.append("Certificaciones: " + "; ".join(certs))
    L.append("Idiomas: " + "; ".join(f"{i.get('idioma')}: {i.get('nivel')}" for i in b.get("idiomas") or [] if isinstance(i, dict)))
    h = b.get("habilidades")
    L.append("Habilidades: " + (json.dumps(h, ensure_ascii=False)[:800] if h else ""))
    return "\n".join(x for x in L if x)[:5500]


def _puntuar_palabras(cv: str, o: dict):
    toks = lambda s: set(re.findall(r"[a-záéíóúñ+#.]{3,}", s.lower()))  # noqa: E731
    clave = {"cloud", "python", "docker", "linux", "devops", "azure", "gcp", "google", "aws", "node", "redes",
             "sistemas", "soporte", "ia", "ai", "automatización", "ciberseguridad", "networking", "windows",
             "servidores", "kubernetes", "sql"}
    t, c = toks(o["titulo"] + " " + o["descripcion"]), toks(cv)
    comun = sorted(t & c & clave)
    pts = min(100, 15 * len(comun) + (15 if toks(o["titulo"]) & clave else 0))
    return pts, "Coincidencias: " + (", ".join(comun) or "ninguna"), "palabras"


def puntuar_una(cv: str, o: dict):
    p = ("Eres un reclutador técnico. Puntúa de 0 a 100 el encaje del CV con la oferta "
         f"(perfil junior, {UBIC_DEFECTO} o remoto). Penaliza si pide senior/muchos años, otro idioma "
         "que no consta o tecnologías ausentes del CV. Responde SOLO un JSON: "
         '{"puntuacion": int, "motivo": "una frase en español"}.\n\n=== CV ===\n' + cv +
         f"\n\n=== OFERTA ===\n{o['titulo']} - {o['empresa']} - {o['ubicacion']}\n{o['descripcion'][:3500]}")
    if ai.es_demo():
        return _puntuar_palabras(cv, o)
    try:
        j = ai.preguntar_json(p, perfil="fast", intentos=2)
        return max(0, min(100, int(j["puntuacion"]))), str(j["motivo"])[:300], "ia"
    except Exception as e:  # noqa: BLE001
        log(f"puntuación IA falló ({e}); uso palabras clave")
        return _puntuar_palabras(cv, o)


def puntuar(ids: list[str] | None = None, maximo: int = 20, todas: bool = False, progreso=None) -> list[dict]:
    con = db()
    if ids:
        q = "SELECT * FROM ofertas WHERE id IN (%s)" % ",".join("?" * len(ids))
        filas = con.execute(q, ids).fetchall()
    else:
        filas = con.execute("SELECT * FROM ofertas" + ("" if todas else " WHERE puntuacion IS NULL")).fetchall()
    filas = filas[:maximo]
    cv = cv_resumen()
    hechas = []
    for i, r in enumerate(filas, 1):
        o = dict(r)
        if progreso:
            progreso(f"Puntuando {i}/{len(filas)}: {o['titulo'][:50]}")
        pts, motivo, motor = puntuar_una(cv, o)
        con.execute("UPDATE ofertas SET puntuacion=?,motivo=?,motor=? WHERE id=?", (pts, motivo, motor, o["id"]))
        con.commit()
        hechas.append(ficha(o["id"]))
    return hechas


# --------------------------------------------------------------------------- #
# Consulta
# --------------------------------------------------------------------------- #
def ficha(oid: str, completa: bool = False) -> dict | None:
    r = db().execute("SELECT * FROM ofertas WHERE id=?", (oid,)).fetchone()
    if not r:
        return None
    d = dict(r)
    if not completa:
        d["descripcion"] = d["descripcion"][:400]
    d["estado"] = None
    if d.get("cand_id"):
        c = ap.obtener(d["cand_id"])
        d["estado"] = c["estado"] if c else None
    d["marca"] = d.get("marca") or "nueva"
    if d["estado"] == "enviada" and d["marca"] != "enviada":
        d["marca"] = "enviada"
    return d


def listar(minimo: int = 0, maximo: int = 1000, solo_puntuadas: bool = False,
           marca: str = "", busqueda_id: int = 0, q: str = "") -> list[dict]:
    """Ofertas guardadas por puntuación. marca: ''=todas salvo descartadas, 'todas', o una marca concreta."""
    w, a = ["COALESCE(puntuacion,-1)>=?"], [minimo if minimo else -1]
    if solo_puntuadas:
        w.append("puntuacion IS NOT NULL")
    if marca == "":
        w.append("COALESCE(marca,'nueva')!='descartada'")
    elif marca != "todas":
        w.append("COALESCE(marca,'nueva')=?"); a.append(marca)
    if busqueda_id:
        w.append("id IN (SELECT oferta_id FROM oferta_busqueda WHERE busqueda_id=?)"); a.append(busqueda_id)
    if q:
        w.append("(titulo LIKE ? OR empresa LIKE ?)"); a += [f"%{q}%"] * 2
    sql = ("SELECT id FROM ofertas WHERE " + " AND ".join(w) +
           " ORDER BY puntuacion IS NULL, puntuacion DESC, creada DESC LIMIT ?")
    return [ficha(r["id"]) for r in db().execute(sql, (*a, maximo))]


def poner_marca(oid: str, marca: str) -> dict:
    if marca not in MARCAS:
        raise RuntimeError(f"Estado no válido: {marca}")
    con = db()
    if not con.execute("SELECT 1 FROM ofertas WHERE id=?", (oid,)).fetchone():
        raise RuntimeError(f"No existe la oferta {oid}")
    con.execute("UPDATE ofertas SET marca=? WHERE id=?", (marca, oid))
    con.commit()
    return ficha(oid)


def historial(limite: int = 50) -> list[dict]:
    return [dict(r) for r in db().execute(
        "SELECT b.*, (SELECT COUNT(*) FROM oferta_busqueda WHERE busqueda_id=b.id) AS guardadas "
        "FROM busquedas b ORDER BY b.id DESC LIMIT ?", (limite,))]


# --------------------------------------------------------------------------- #
# Generar CV + carta con el motor existente, y registro
# --------------------------------------------------------------------------- #
def generar(oid: str, plantilla: str = "canva", progreso=None) -> dict:
    o = ficha(oid, completa=True)
    if not o:
        raise RuntimeError(f"No existe la oferta {oid}")
    base = yaml.safe_load(CV_BASE.read_text(encoding="utf-8")) or {}
    texto = (f"{o['titulo']}\nEmpresa: {o['empresa']}\nUbicación: {o['ubicacion']}\n"
             f"Enlace: {o['url']}\n\n{o['descripcion']}")
    if progreso:
        progreso("Sacando requisitos y palabras clave…")
    oferta = tailor.analizar_oferta(texto)
    oferta["empresa"] = oferta.get("empresa") or o["empresa"]
    oferta["puesto"] = oferta.get("puesto") or o["titulo"]
    oferta["url"] = o["url"]
    cv, _ = tailor.adaptar(base, oferta, progreso=progreso)
    idioma = oferta.get("idioma_oferta") or "es"
    ref = f"{_dt.datetime.now():%Y%m%d-%H%M%S}-{slug(oferta['empresa'])}-{slug(oferta['puesto'])}"
    limpia = {k: v for k, v in oferta.items() if k != "texto"}
    (OFERTAS / f"{ref}.txt").write_text(texto, encoding="utf-8")
    if progreso:
        progreso("Generando PDF del CV y la carta…")
    rutas = render.render(cv, oferta, SALIDAS / ref, plantilla, idioma, base)
    (SALIDAS / f"{ref}.json").write_text(
        json.dumps({"oferta": limpia, "cv": cv, "plantilla": plantilla, "idioma": idioma,
                    "etiqueta": "OFERTAS"}, ensure_ascii=False, indent=1), encoding="utf-8")
    cid = ap.crear(oferta["empresa"], oferta["puesto"], url=o["url"], fuente=f"ofertas/{o['fuente']}",
                   email_contacto=o.get("email_contacto") or "", ficheros={k: str(v) for k, v in rutas.items()},
                   oferta_txt=str(OFERTAS / f"{ref}.txt"), datos={"cv": cv, "oferta": limpia, "plantilla": plantilla, "idioma": idioma})
    con = db()
    con.execute("UPDATE ofertas SET ref=?, cand_id=?, marca=CASE WHEN marca='enviada' THEN marca ELSE 'cv_generado' END WHERE id=?", (ref, cid, oid))
    con.commit()
    return {"ref": ref, "cand_id": cid, "idioma": idioma, "titular": cv.get("titular"),
            "notas_para_candidato": cv.get("notas_para_candidato") or [],
            "pdf_cv": f"/api/pdf/{ref}?tipo=cv" if "cv_pdf" in rutas else None,
            "pdf_carta": f"/api/pdf/{ref}?tipo=carta" if "carta_pdf" in rutas else None,
            "ficheros": {k: str(v) for k, v in rutas.items()}}


def marcar_enviada(oid: str, nota: str = "") -> dict:
    """Solo REGISTRA que el candidato la envió a mano. No envía nada."""
    o = ficha(oid)
    if not o:
        raise RuntimeError(f"No existe la oferta {oid}")
    if not o.get("cand_id"):
        raise RuntimeError("Primero genera el CV adaptado: así hay candidatura que marcar.")
    r = ap.submit_manual(o["cand_id"], nota or "Marcada como enviada desde Ofertas")
    con = db()
    con.execute("UPDATE ofertas SET marca='enviada' WHERE id=?", (oid,))
    con.commit()
    return r


def _ids_fuente(con, fuente: str, ids: list[str]) -> set[str]:
    if not ids:
        return set()
    q = ",".join("?" * len(ids))
    return {r[0] for r in con.execute(f"SELECT id FROM ofertas WHERE fuente=? AND id IN ({q})", (fuente, *ids))}
