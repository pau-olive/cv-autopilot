"""Motor heurístico del MODO DEMO: análisis de ofertas y selección del CV sin IA.

Produce exactamente el mismo JSON que devolvería el modelo (mismo esquema de
índices), así que el resto del sistema no distingue un motor de otro: el CV se
monta igual en Python, pasa por el mismo validador anti-invenciones y por el
mismo control de calidad del PDF.

Cómo decide:
  * Oferta: puesto, empresa y ubicación por etiquetas ("Empresa:", "Location:"),
    idioma por palabras funcionales, tecnologías contra un catálogo cerrado y
    requisitos por las viñetas que siguen a cada encabezado.
  * CV: puntúa cada bullet, certificación y habilidad por las palabras que
    comparte con la oferta (raíces de 6 letras, para que "servidor" case con
    "servidores") y ordena de más a menos relevante.
  * Titular, enfoque y carta salen de plantillas por idioma que solo rellenan
    huecos con datos literales del CV base (traducidos con el diccionario fijo
    de traducciones.yaml cuando la oferta está en inglés o catalán).

No pretende escribir como un modelo: pretende que el proyecto se pueda clonar,
arrancar y probar de punta a punta sin claves.
"""
from __future__ import annotations

import json
import re
import unicodedata

# --------------------------------------------------------------------------- #
# Utilidades
# --------------------------------------------------------------------------- #
VACIAS = set("""
de la el los las y o u en con para por del al un una unos unas que se su sus es son
como mas muy sin sobre entre tu te le les lo nos mi mis este esta estos estas ese esa
the and or of to in on for with a an is are be as at by from your our we you it this that
will have has can all any per i els les amb per una uns del dels al als que es
experiencia experience trabajo work equipo team empresa company puesto position oferta
buscamos ofrecemos looking offer requisitos requirements valorable funciones tareas
""".split())

TECNOLOGIAS = [
    "AWS", "Azure", "Google Cloud", "GCP", "Terraform", "Ansible", "Kubernetes",
    "Docker", "Jenkins", "GitLab", "GitHub", "Git", "Bash", "PowerShell", "Python",
    "Node.js", "Java", "PHP", "SQL", "PostgreSQL", "MySQL", "TCP/IP", "DNS", "DHCP",
    "VPN", "Firewall", "VLAN", "Active Directory", "LDAP", "Microsoft 365",
    "Office 365", "SharePoint", "Intune", "VMware", "Hyper-V", "Proxmox", "Zabbix",
    "Nagios", "Grafana", "Prometheus", "Jira", "ServiceNow", "Veeam", "Ubuntu",
    "Debian", "Red Hat", "Windows Server", "Windows", "Linux", "ITIL", "Scrum",
    "DevOps", "CI/CD", "Cisco", "Wifi", "Redes", "Ciberseguridad", "Helpdesk",
]

_PALABRAS_IDIOMA = {
    "es": {"de", "el", "la", "y", "que", "en", "los", "con", "para", "del", "las", "una", "buscamos"},
    "en": {"the", "and", "of", "to", "in", "with", "for", "you", "we", "our", "will", "are"},
    "ca": {"i", "amb", "els", "per", "les", "una", "busquem", "és", "també", "aquesta", "oferim"},
}

_ETIQUETAS = {
    "puesto": r"puesto|position|job title|role|lloc de treball|lloc",
    "empresa": r"empresa|company|employer|companyia",
    "ubicacion": r"ubicaci[oó]n?|location|localizaci[oó]n|lugar",
    "contrato": r"contrato|contract|contracte|tipo de contrato",
}


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = s.encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def _raices(texto: str) -> set[str]:
    return {w[:6] for w in norm(texto).split() if len(w) >= 4 and w not in VACIAS}


def _tecnologias_en(texto: str) -> list[str]:
    n = f" {norm(texto)} "
    return [t for t in TECNOLOGIAS if f" {norm(t)} " in n]


def _idioma(texto: str) -> str:
    pal = re.findall(r"[a-zàèéíòóúïüç·']+", texto.lower())
    cuenta = {k: sum(w in v for w in pal) for k, v in _PALABRAS_IDIOMA.items()}
    if cuenta["ca"] >= 4 and cuenta["ca"] >= cuenta["es"] * 0.6:
        return "ca"
    return max(("es", "en"), key=lambda k: cuenta[k])


# --------------------------------------------------------------------------- #
# Análisis de la oferta
# --------------------------------------------------------------------------- #
def analizar(texto: str) -> dict:
    lineas = [l.strip() for l in (texto or "").splitlines() if l.strip()]
    datos: dict[str, str] = {}
    for l in lineas[:25]:
        for campo, pat in _ETIQUETAS.items():
            m = re.match(rf"^(?:{pat})\s*:\s*(.+)$", l, re.I)
            if m and campo not in datos:
                datos[campo] = m.group(1).strip()
    puesto = datos.get("puesto") or (lineas[0] if lineas else "")
    puesto = re.sub(r"^(oferta|job|vacante)\s*:\s*", "", puesto, flags=re.I)[:120]

    bajo = texto.lower()
    if re.search(r"remot|teletrabajo|teletreball|remote", bajo):
        modalidad = "híbrido" if re.search(r"h[ií]brid|hybrid", bajo) else "remoto"
    elif re.search(r"h[ií]brid|hybrid", bajo):
        modalidad = "híbrido"
    elif re.search(r"presencial|on-site|onsite", bajo):
        modalidad = "presencial"
    else:
        modalidad = ""

    # requisitos: viñetas bajo un encabezado de requisitos o de "valorable"
    imprescindibles, valorables, actual = [], [], None
    for l in lineas:
        cab = norm(l)
        if re.search(r"valor|nice to have|desirable|se valora|plus|es valorara", cab) and len(l) < 60:
            actual = valorables
            continue
        if re.search(r"requisit|requirement|imprescindible|must have|necesitamos|what you need|perfil", cab) and len(l) < 60:
            actual = imprescindibles
            continue
        if re.search(r"ofrecemos|we offer|oferim|funciones|responsabilidades|responsibilities|tasques|beneficios", cab) and len(l) < 60:
            actual = None
            continue
        if actual is not None and re.match(r"^[-*•·]\s*", l):
            actual.append(re.sub(r"^[-*•·]\s*", "", l))

    tecnologias = _tecnologias_en(texto)
    email = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", texto or "")
    cuerpo = [l for l in lineas[1:]
              if not any(re.match(rf"^(?:{pat})\s*:", l, re.I) for pat in _ETIQUETAS.values())]
    frases = re.split(r"(?<=[.!?])\s+", " ".join(cuerpo))
    return {
        "empresa": datos.get("empresa", ""),
        "puesto": puesto,
        "ubicacion": datos.get("ubicacion", ""),
        "modalidad": modalidad,
        "tipo_contrato": datos.get("contrato", ""),
        "idioma_oferta": _idioma(texto),
        "email_contacto": email.group(0) if email else "",
        "requisitos_imprescindibles": imprescindibles[:12],
        "requisitos_valorables": valorables[:12],
        "tecnologias": tecnologias,
        "palabras_clave_ats": tecnologias[:10],
        "resumen": " ".join(frases[:2])[:300],
    }


# --------------------------------------------------------------------------- #
# Selección del CV (mismo esquema que el plan de la IA)
# --------------------------------------------------------------------------- #
def _hab_planas(hab):
    out, i = [], 0
    if isinstance(hab, dict):
        for grupo, lista in hab.items():
            for v in lista or []:
                out.append((grupo, v if isinstance(v, str) else v.get("nombre", ""), i))
                i += 1
    else:
        for v in hab or []:
            out.append(("", v if isinstance(v, str) else v.get("nombre", ""), i))
            i += 1
    return out


def _orden(items: list, puntos) -> list[int]:
    return sorted(range(len(items)), key=lambda i: (-puntos(items[i]), i))


_PROPIOS = {norm(t) for t in TECNOLOGIAS} | {"microsoft", "google", "amazon"}


def _minuscula(s: str) -> str:
    """Primera letra en minúscula salvo nombres propios ("Linux", "Docker", "AWS")."""
    s = str(s or "").strip()
    primera = s.split(" ", 1)[0]
    if not primera or norm(primera) in _PROPIOS or primera[1:2].isupper():
        return s
    return s[:1].lower() + s[1:]


def _sin_punto(s: str) -> str:
    return _minuscula(str(s or "").strip().rstrip("."))


def _lista(items: list[str], y: str) -> str:
    items = [x for x in items if x]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + f" {y} " + items[-1]


def plan(base: dict, oferta: dict, traducciones: dict | None = None) -> dict:
    texto_oferta = " ".join([
        str(oferta.get("puesto", "")), str(oferta.get("texto", "")),
        " ".join(oferta.get("tecnologias") or []),
        " ".join(oferta.get("requisitos_imprescindibles") or []),
        " ".join(oferta.get("requisitos_valorables") or []),
    ])
    clave = _raices(texto_oferta)
    tecs_oferta = {norm(t) for t in (oferta.get("tecnologias") or _tecnologias_en(texto_oferta))}

    def puntos(texto: str) -> int:
        r = _raices(texto)
        extra = sum(3 for t in tecs_oferta if t and f" {t} " in f" {norm(texto)} ")
        return len(r & clave) + extra

    exp = base.get("experiencia") or []
    orden_exp = _orden(exp, lambda e: sum(puntos(b) for b in e.get("bullets") or [])
                       + puntos(e.get("puesto", "")))
    bullets = {}
    for i in orden_exp:
        bl = exp[i].get("bullets") or []
        orden = _orden(bl, puntos)
        con_puntos = [j for j in orden if puntos(bl[j]) > 0]
        bullets[str(i)] = con_puntos if len(con_puntos) >= 2 else orden[:max(2, len(con_puntos))]

    certs = base.get("certificaciones") or []
    orden_cert = _orden(certs, lambda c: puntos(c.get("nombre", "") if isinstance(c, dict) else str(c)))

    planas = _hab_planas(base.get("habilidades"))
    orden_hab = sorted(planas, key=lambda h: (-puntos(h[1]), h[2]))
    mostrar = [h[2] for h in orden_hab][:14]

    # habilidades añadidas: tecnologías de la oferta escritas tal cual en el base
    plano_base = norm(json.dumps({k: v for k, v in base.items() if k != "certificaciones"},
                                 ensure_ascii=False))
    ya = " ".join(norm(h[1]) for h in planas)
    anadir = []
    for t in oferta.get("tecnologias") or []:
        nt = norm(t)
        if nt and f" {nt} " in f" {plano_base} " and nt not in ya and len(anadir) < 3:
            anadir.append({"nombre": t, "grupo": planas[0][0] if planas else "tecnicas",
                           "respaldo": "experiencia"})

    plano_todo = norm(json.dumps(base, ensure_ascii=False))
    respaldadas = [t for t in (oferta.get("tecnologias") or []) if f" {norm(t)} " in f" {plano_todo} "]
    faltan = [t for t in (oferta.get("tecnologias") or []) if f" {norm(t)} " not in f" {plano_todo} "]
    notas = [f"La oferta menciona {t} y tu CV base no lo recoge." for t in faltan[:6]]
    for r in oferta.get("requisitos_imprescindibles") or []:
        m = re.search(r"(\d+)\s*(?:\+\s*)?(?:años|anys|years)", r, re.I)
        if m:
            notas.append(f"La oferta pide {m.group(1)} años de experiencia: revisa si los cumples.")
            break

    idioma = str(oferta.get("idioma_oferta") or "es")[:2]
    tr = (traducciones or {}).get(idioma, {}) if idioma != "es" else {}

    def t(s: str) -> str:
        return tr.get(str(s).strip(), str(s))

    e0 = exp[orden_exp[0]] if exp else {}
    e1 = exp[orden_exp[1]] if len(exp) > 1 else {}
    b0 = [t(exp[orden_exp[0]]["bullets"][j]) for j in bullets[str(orden_exp[0])][:3]] if exp else []
    b1 = [t(e1["bullets"][j]) for j in bullets[str(orden_exp[1])][:1]] if e1 else []
    habs = [t(planas[k][1]) for k in mostrar[:3]]
    form = t((base.get("formacion") or [{}])[0].get("titulo", ""))
    certs_ok = [c.get("nombre", "") for c in (certs[i] for i in orden_cert)
                if isinstance(c, dict) and "curso" not in str(c.get("estado", "")).lower()][:2]
    puesto = str(oferta.get("puesto") or "").strip()
    empresa = str(oferta.get("empresa") or "").strip()
    titular = str((base.get("personal") or {}).get("titular", ""))[:90]

    if idioma == "en":
        y = "and"
        enfoque = (f"I work as {t(e0.get('puesto', ''))} at {e0.get('empresa', '')} and I bring "
                   f"hands-on experience with {_lista([_minuscula(h) for h in habs], y)}. "
                   f"That is the kind of work this role asks for, and it is what I do every day.")
        cuerpo = [
            f"I am writing to apply for the {puesto} position" + (f" at {empresa}" if empresa else "")
            + f". I currently work as {t(e0.get('puesto', ''))} at {e0.get('empresa', '')}, and the "
            "day-to-day work described in the offer is very close to what I already do.",
            "In my current role I am responsible for the following: "
            + "; ".join(_sin_punto(b) for b in b0) + ".",
            (f"Before that, I worked as {t(e1.get('puesto', ''))} at {e1.get('empresa', '')}, where my "
             f"work included {_sin_punto(b1[0])}. " if b1 else "")
            + (f"I also hold a {form}" if form else "")
            + (f" and certifications such as {_lista(certs_ok, y)}." if certs_ok else "."),
            "I would be glad to talk with your team" + (f" at {empresa}" if empresa else "")
            + " and explain in an interview how I can help from the first day. "
            "Thank you for your time and consideration.",
        ]
        carta = {"asunto": f"Application: {puesto}", "saludo": "Dear Hiring Team,",
                 "despedida": "Kind regards,"}
    elif idioma == "ca":
        y = "i"
        enfoque = (f"Treballo com a {t(e0.get('puesto', ''))} a {e0.get('empresa', '')} i aporto "
                   f"experiència pràctica amb {_lista([_minuscula(h) for h in habs], y)}. És la feina "
                   "que demana aquesta posició i també és el que faig cada dia amb els meus equips.")
        cuerpo = [
            f"Us escric per presentar la meva candidatura a la posició de {puesto}"
            + (f" a {empresa}" if empresa else "")
            + f". Actualment treballo com a {t(e0.get('puesto', ''))} a {e0.get('empresa', '')}, i "
            "les tasques que descriu l'oferta són molt properes a les que ja faig.",
            "A la meva feina actual em faig càrrec del següent: "
            + "; ".join(_sin_punto(b) for b in b0) + ".",
            (f"Abans vaig treballar com a {t(e1.get('puesto', ''))} a {e1.get('empresa', '')}, on "
             f"també em vaig ocupar de: {_sin_punto(b1[0])}. " if b1 else "")
            + (f"També tinc el {form}" if form else "")
            + (f" i certificacions com {_lista(certs_ok, y)}." if certs_ok else "."),
            "M'agradaria molt conèixer l'equip" + (f" de {empresa}" if empresa else "")
            + " i explicar-vos en una entrevista com puc ajudar des del primer dia. "
            "Gràcies pel vostre temps i per la vostra atenció.",
        ]
        carta = {"asunto": f"Candidatura: {puesto}", "saludo": "Benvolgut equip de selecció:",
                 "despedida": "Ben cordialment,"}
    else:
        y = "y"
        enfoque = (f"Trabajo como {e0.get('puesto', '')} en {e0.get('empresa', '')} y aporto "
                   f"experiencia práctica en {_lista([_minuscula(h) for h in habs], y)}. Es el tipo "
                   "de trabajo que pide este puesto y lo que hago cada día con mi equipo.")
        cuerpo = [
            f"Les escribo para presentar mi candidatura al puesto de {puesto}"
            + (f" en {empresa}" if empresa else "")
            + f". Actualmente trabajo como {e0.get('puesto', '')} en {e0.get('empresa', '')}, y las "
            "tareas que describe la oferta son muy parecidas a las que ya hago a diario.",
            "En mi puesto actual me encargo de lo siguiente: "
            + "; ".join(_sin_punto(b) for b in b0) + ".",
            (f"Antes trabajé como {e1.get('puesto', '')} en {e1.get('empresa', '')}, donde también "
             f"me ocupé de: {_sin_punto(b1[0])}. " if b1 else "")
            + (f"Además, tengo el {form}" if form else "")
            + (f" y certificaciones como {_lista(certs_ok, y)}." if certs_ok else "."),
            "Me encantaría conocer al equipo" + (f" de {empresa}" if empresa else "")
            + " y explicarles en una entrevista cómo puedo ayudar desde el primer día. "
            "Gracias por su tiempo y su atención.",
        ]
        carta = {"asunto": f"Candidatura: {puesto}", "saludo": "Estimado equipo de selección:",
                 "despedida": "Atentamente,"}
    carta["cuerpo"] = "\n\n".join(p for p in cuerpo if p.strip(" ."))

    return {
        "titular": titular,
        "enfoque": enfoque,
        "orden_experiencia": orden_exp,
        "bullets": bullets,
        "orden_certificaciones": orden_cert,
        "habilidades": {"mostrar": mostrar, "anadir": anadir},
        "palabras_clave_ats": respaldadas[:10],
        "carta": carta,
        "notas_para_candidato": notas,
    }
