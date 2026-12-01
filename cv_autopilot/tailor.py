"""Adaptación del CV base a una oferta concreta. MODO FIEL.

Desde el 9/09/2026 la IA **no redacta el CV**: solo SELECCIONA y ORDENA.

Lo que la IA decide (y es lo único que decide):
  - en qué orden van las experiencias, y qué bullets de cada una se muestran,
  - en qué orden van las certificaciones (para que el ATS vea antes lo que
    pide la oferta),
  - QUÉ HABILIDADES se enseñan en cada oferta: elige las relevantes, descarta
    las que no pintan nada, y puede añadir términos de la oferta SIEMPRE que
    esas palabras ya estén escritas en el CV base (en un bullet, una
    certificación o la formación). El validador lo comprueba literalmente.
  - un TITULAR corto y un ENFOQUE breve (2-3 frases) orientados al puesto,
  - las palabras clave ATS que el CV ya respalda,
  - la carta de presentación (documento aparte, ese sí se redacta).

El texto de la experiencia lo copia Python LITERALMENTE de `data/cv_base.yaml`:
la IA devuelve índices, no frases. Así es imposible que parafrasee, adorne o
invente funciones. El validador lo comprueba después carácter a carácter.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from . import ai
from .config import log

MAX_INTENTOS = 3


# --------------------------------------------------------------------------- #
# Normalización y utilidades
# --------------------------------------------------------------------------- #
def norm(s: str) -> str:
    """Minúsculas, sin acentos, sin puntuación ni espacios extra."""
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = s.encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def texto_plano_base(base: dict) -> str:
    """Todo el contenido del CV base como un único texto, para comprobaciones."""
    return norm(json.dumps(base, ensure_ascii=False))


def _plano_sin_en_curso(base: dict) -> str:
    """Igual que texto_plano_base pero sin las certificaciones EN CURSO: lo que
    solo sale de ellas (ej. 'CCNA') no respalda una habilidad."""
    b = dict(base)
    b["certificaciones"] = [
        c for c in (base.get("certificaciones") or [])
        if not (isinstance(c, dict)
                and str(c.get("estado", "")).strip().lower() in ("en curso", "cursando"))
    ]
    b.pop("_origen", None)
    return norm(json.dumps(b, ensure_ascii=False))


# --------------------------------------------------------------------------- #
# Carga de la oferta
# --------------------------------------------------------------------------- #
_TAGS = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.S | re.I)
_HTML = re.compile(r"<[^>]+>")


def texto_oferta(entrada: str) -> str:
    """Acepta texto pegado, una ruta a fichero o una URL."""
    p = Path(entrada)
    if p.exists() and p.is_file():
        if p.suffix.lower() in (".pdf", ".docx", ".doc"):
            from .parse import extraer_texto
            return extraer_texto(p)
        return p.read_text(encoding="utf-8", errors="replace")

    if entrada.strip().lower().startswith(("http://", "https://")):
        import urllib.error
        import urllib.request

        req = urllib.request.Request(
            entrada.strip(),
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
                ),
                "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as r:
                html = r.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise RuntimeError(
                f"No se pudo descargar la oferta ({e}). Muchos portales "
                "(LinkedIn, InfoJobs) bloquean bots: copia el texto de la oferta "
                "a un fichero y pásalo como ruta."
            ) from e
        html = _TAGS.sub(" ", html)
        texto = _HTML.sub("\n", html)
        texto = re.sub(r"\n{3,}", "\n\n", texto)
        texto = "\n".join(l.strip() for l in texto.splitlines() if l.strip())
        if len(texto) < 200:
            raise RuntimeError(
                "La página descargada casi no tiene texto (probable muro de login "
                "o render por JavaScript). Copia la oferta a un fichero de texto."
            )
        return texto

    return entrada


# --------------------------------------------------------------------------- #
# Análisis de la oferta
# --------------------------------------------------------------------------- #
SISTEMA_OFERTA = (
    "Eres un analista de ofertas de empleo. Extraes los datos de una oferta tal y "
    "como están escritos, sin inventar. Si un dato no aparece, cadena vacía. "
    "Responde en español salvo el campo idioma_oferta."
)


# 8/11: RemoteOK mete en cada oferta una trampa para bots ("Please mention the
# word **DECENT** and tag RMjEz...= when applying..."), y el tag lleva la IP
# del servidor en base64. La IA la copiaba en la carta. Se quita antes de
# pasarle la oferta y el validador la rechaza si aun asi aparece.
_TRAMPA_BOT = re.compile(
    r"Please mention the word\s*\**\s*\w+\s*\**.*?(?:completely|application)\.?"
    r"(?:\s*\(#?[A-Za-z0-9+/=]{8,}\)?)?", re.I | re.S)
_TAG_BOT = re.compile(r"#?\bRM[A-Za-z0-9+/]{10,}={0,2}")


def _arreglar_mojibake(t: str) -> str:
    """UTF-8 leido como Latin-1 ("Â¡", "Ã¡", "ð"): se deshace si cuadra."""
    if not re.search(r"[ÃÂð]", t):
        return t
    for cod in ("cp1252", "latin-1"):
        try:
            return t.encode(cod).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
    return t


# 8/11 (prueba masiva): algunas ofertas esconden frases dirigidas a la IA que
# redacta la candidatura (que se delate, que meta una palabra de control...).
# Se quita la FRASE entera antes de que la IA la lea.
_FRASE_PARA_IA = re.compile(
    r"if you(?:'|’| a)re an? (?:ai|llm|language model|bot|chatgpt)|\[llm|i am an? (?:llm|ai\b)|"
    r"ignore (?:all |any )?(?:previous|prior) instructions|"
    r"(?:to (?:confirm|show) (?:that )?you(?:'|’)?ve read|include the word|mention the word|"
    r"incluye la palabra|menciona la palabra)", re.I)


def _quitar_frases_para_ia(t: str) -> str:
    frases = re.split(r"(?<=[.!?])\s+", t)
    return " ".join(f for f in frases if not _FRASE_PARA_IA.search(f))


def limpiar_texto_oferta(t: str) -> str:
    t = _arreglar_mojibake(t or "")
    t = _TRAMPA_BOT.sub(" ", t)
    t = _TAG_BOT.sub(" ", t)
    return _quitar_frases_para_ia(t)


def analizar_oferta(texto: str) -> dict:
    texto = limpiar_texto_oferta(texto)
    prompt = (
        "Analiza esta oferta de empleo y devuelve este JSON:\n"
        '{"empresa":"","puesto":"","ubicacion":"","modalidad":"presencial|híbrido|remoto|",'
        '"tipo_contrato":"","idioma_oferta":"es|ca|en","email_contacto":"",'
        '"requisitos_imprescindibles":[],"requisitos_valorables":[],'
        '"tecnologias":[],"palabras_clave_ats":[],"resumen":"2 frases"}\n\n'
        "Oferta:\n-----\n" + texto[:16000] + "\n-----"
    )
    prompt += (
        "\n\nidioma_oferta: código ISO 639-1 del idioma en que está ESCRITA la "
        "oferta (es, ca, en, nl, fr, de, pt, it…), aunque no sea es/ca/en."
    )
    if ai.es_demo():
        from . import demo_ia
        d = demo_ia.analizar(texto)
    else:
        d = ai.preguntar_json(prompt, perfil="smart", system=SISTEMA_OFERTA)
    if not isinstance(d, dict):
        raise RuntimeError("El análisis de la oferta no devolvió un objeto JSON")
    d.setdefault("empresa", "")
    d.setdefault("puesto", "")
    # 27/10: una oferta en neerlandés salía con idioma "" y la carta en
    # castellano. Solo hay plantillas y redacción en es/ca/en: cualquier otro
    # idioma se escribe en inglés (lengua franca) y se avisa al candidato.
    idi = str(d.get("idioma_oferta") or "").strip().lower()[:2]
    if idi not in IDIOMAS_SOPORTADOS:
        d["idioma_original"] = idi or "desconocido"
        d["idioma_oferta"] = "en"
    else:
        d["idioma_oferta"] = idi
    d["texto"] = texto
    return d


IDIOMAS_SOPORTADOS = {"es": "castellano", "ca": "catalán", "en": "inglés"}


# --------------------------------------------------------------------------- #
# Validación anti-alucinación
# --------------------------------------------------------------------------- #
@dataclass
class Validacion:
    errores: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errores

    def añade(self, msg: str) -> None:
        self.errores.append(msg)


_NUMERO = re.compile(r"\b(\d[\d.,]*)\s*(%|años|anos|years|\+)?", re.I)


def _cifras(texto: str) -> set[str]:
    """Cifras significativas de un texto (para detectar métricas inventadas)."""
    out = set()
    for m in _NUMERO.finditer(texto or ""):
        n = m.group(1).replace(".", "").replace(",", "")
        if n and n not in {"1", "2", "3", "4", "5", "6", "7", "8", "9", "0"}:
            out.add(n)
    return out


# Tecnologías que la IA tiende a colar desde la oferta al texto libre. Solo se
# comprueban estas: una lista cerrada evita falsos positivos con palabra común.
_TECNOLOGIAS = [
    "aws", "azure", "gcp", "google cloud", "terraform", "cloudformation",
    "ansible", "kubernetes", "k8s", "docker", "jenkins", "gitlab", "github",
    "bash", "powershell", "python", "node.js", "nodejs", "java", "php", "sql",
    "tcp/ip", "dns", "dhcp", "vpn", "firewall", "firewalls", "vlan", "proxy",
    "active directory", "ldap", "office 365", "microsoft 365", "sharepoint",
    "vmware", "hyper-v", "proxmox", "zabbix", "nagios", "grafana", "prometheus",
    "jira", "servicenow", "sccm", "intune", "veeam", "ubuntu", "debian",
    "centos", "red hat", "windows server", "linux", "itil", "scrum", "devops",
]

# Si la frase dice que quiere aprenderlo, no es una afirmación de dominio.
_INTENCION = (
    "aprender", "aprendiendo", "profundizar", "formarme", "formación en",
    "disposición", "disposicion", "interés", "interes", "familiarizarme",
    "ampliar", "crecer", "motivación", "motivacion", "ganas de", "quiero",
    "deseo", "en curso", "cursando", "estudiando", "iniciarme", "adquirir",
)


def _variantes_puesto(puesto: str) -> list[str]:
    """Formas normalizadas en que la IA cita el título de la oferta.

    27/10: "Administrador/a Microsoft 365 Junior" lo citaba la carta como
    "Administrador Microsoft 365 Junior" y ya no casaba con el título exacto,
    así que "Microsoft 365" y "365" se daban por inventados y la candidatura
    moría tras 3 intentos. Se aceptan también sin "/a" y sin paréntesis.
    """
    p = str(puesto or "")
    sin_genero = re.sub(r"/(a|as|os|e)\b", "", p, flags=re.I)
    sin_par = re.sub(r"\([^)]*\)", " ", sin_genero)
    out = []
    for v in (p, sin_genero, sin_par):
        n = norm(v)
        if n and n not in out:
            out.append(n)
    return sorted(out, key=len, reverse=True)


def _quitar_puesto(frase_n: str, puesto: str) -> str:
    for v in _variantes_puesto(puesto):
        if v in frase_n:
            frase_n = frase_n.replace(v, " ")
    return frase_n


def _tecnologias_no_respaldadas(texto: str, plano: str,
                                 puesto: str = "") -> list[tuple[str, str]]:
    """Tecnologías afirmadas en texto libre que el CV base no menciona."""
    fallos = []
    plano_n = norm(plano)
    for frase in re.split(r"(?<=[.;:!?])\s+|\n+", texto or ""):
        frase_n = norm(frase)
        if not frase_n or any(m in frase_n for m in _INTENCION):
            continue
        # Citar el título exacto de la oferta no es reivindicar la tecnología
        # que lleve en el nombre (ej. "candidatura al puesto de DevOps & AI
        # Platform Support Technician"): no es una afirmación de dominio.
        frase_n = _quitar_puesto(frase_n, puesto)
        for tec in _TECNOLOGIAS:
            # norm() aplasta la puntuación: "tcp/ip" -> "tcp ip", "node.js" -> "node js".
            tec_n = norm(tec)
            if not tec_n or tec_n in plano_n:
                continue
            if re.search(rf"(?<!\w){re.escape(tec_n)}(?!\w)", frase_n):
                fallos.append((tec, frase.strip()))
    return fallos


def validar(base: dict, salida: dict, oferta: dict | None = None) -> Validacion:
    """Comprueba que el CV adaptado no contiene NADA que no esté en el CV base."""
    v = Validacion()
    plano = texto_plano_base(base)
    cifras_base = _cifras(json.dumps(base, ensure_ascii=False))

    # --- experiencia: empresas, puestos y fechas deben existir tal cual ---
    exp_base = base.get("experiencia") or []
    idx = {
        (norm(e.get("empresa", "")), norm(e.get("puesto", ""))): e for e in exp_base
    }
    empresas_base = {norm(e.get("empresa", "")) for e in exp_base}
    puestos_base = {norm(e.get("puesto", "")) for e in exp_base}

    exp_sal = salida.get("experiencia") or []
    if len(exp_sal) > len(exp_base):
        v.añade(
            f"El CV adaptado tiene {len(exp_sal)} experiencias y el base solo "
            f"{len(exp_base)}: no puedes añadir puestos."
        )
    for e in exp_sal:
        emp, pue = norm(e.get("empresa", "")), norm(e.get("puesto", ""))
        if emp not in empresas_base:
            v.añade(f"Empresa inventada o alterada: '{e.get('empresa')}'. "
                    f"Permitidas: {[x.get('empresa') for x in exp_base]}")
            continue
        if pue not in puestos_base:
            v.añade(f"Puesto inventado o alterado: '{e.get('puesto')}' "
                    f"(empresa {e.get('empresa')}). "
                    f"Permitidos: {[x.get('puesto') for x in exp_base]}")
            continue
        orig = idx.get((emp, pue))
        if orig is None:
            v.añade(f"La pareja puesto/empresa '{e.get('puesto')}' @ "
                    f"'{e.get('empresa')}' no existe en el CV base.")
            continue
        if norm(e.get("fechas_texto", "")) != norm(orig.get("fechas_texto", "")):
            v.añade(
                f"Fechas alteradas en '{e.get('empresa')}': "
                f"'{e.get('fechas_texto')}' debería ser '{orig.get('fechas_texto')}'."
            )

    # --- formación y certificaciones: solo subconjuntos del base ---
    form_base = {norm(f.get("titulo", "")) for f in (base.get("formacion") or [])}
    for f in salida.get("formacion") or []:
        if norm(f.get("titulo", "")) not in form_base:
            v.añade(f"Formación inventada: '{f.get('titulo')}'.")
    cert_base = {norm(c.get("nombre", "")) for c in (base.get("certificaciones") or [])}
    for c in salida.get("certificaciones") or []:
        nombre = c if isinstance(c, str) else c.get("nombre", "")
        if norm(nombre) not in cert_base:
            v.añade(f"Certificación inventada: '{nombre}'.")

    # --- habilidades: se eligen por oferta, pero cada una ha de estar escrita
    #     literalmente en el CV base (habilidad, bullet, certificación o formación) ---
    hab_base = {norm(val) for _, val, _ in _hab_planas(base.get("habilidades"))}
    vistas: set[str] = set()
    for grupo, etiqueta, _ in _hab_planas(salida.get("habilidades")):
        n = norm(etiqueta)
        if not n:
            continue
        if n in vistas:
            v.añade(f"Habilidad repetida: '{etiqueta}'.")
            continue
        vistas.add(n)
        if n in hab_base:
            continue
        if n not in plano:
            v.añade(
                f"Habilidad añadida no respaldada por el CV base: '{etiqueta}'. "
                "Solo puedes añadir términos que YA estén escritos tal cual en el "
                "CV base (bullets, certificaciones o formación)."
            )
    if not vistas:
        v.añade("El CV adaptado se ha quedado sin habilidades: deja al menos cuatro.")

    # --- bullets: han de ser LITERALES del CV base (modo fiel) ---
    permitidos = {}
    for e in exp_base:
        permitidos[(norm(e.get("empresa", "")), norm(e.get("puesto", "")))] = {
            b.strip() for b in (e.get("bullets") or [])
        }
    for e in exp_sal:
        clave = (norm(e.get("empresa", "")), norm(e.get("puesto", "")))
        vale = permitidos.get(clave, set())
        for b in e.get("bullets") or []:
            if str(b).strip() not in vale:
                v.añade(
                    f"Bullet reescrito en '{e.get('empresa')}': \"{str(b)[:90]}\". "
                    "En modo fiel los bullets se copian literalmente del CV base."
                )

    # --- cifras: nada de métricas inventadas en bullets, perfil o carta ---
    # Las cifras del propio título/empresa de la oferta ("Microsoft 365",
    # "Operador/a Jr Mainframe (24x7)") no son métricas: citarlas es legítimo.
    cifras_ok = cifras_base | _cifras(
        f"{(oferta or {}).get('puesto', '')} {(oferta or {}).get('empresa', '')}")
    textos = [salida.get("perfil", ""), (salida.get("carta") or {}).get("cuerpo", "")]
    for e in exp_sal:
        textos.extend(e.get("bullets") or [])
    for t in textos:
        for n in _cifras(t) - cifras_ok:
            v.añade(f"Cifra inventada '{n}' en: \"{str(t)[:120]}\"")

    # --- titular: es lo que va bajo el nombre (carta y plantillas clásicas).
    #     Copiar el título de la oferta con tecnologías que el candidato no tiene
    #     ("Cloud Security Specialist (AWS)") es atribuírselas. Aquí no vale
    #     la excepción de "estoy citando el puesto". ---
    titular = str(salida.get("titular", "") or "")
    for tec, _ in _tecnologias_no_respaldadas(titular, plano, ""):
        if tec in ("devops", "scrum", "itil"):   # nombres de rol/método, no herramientas
            continue
        v.añade(
            f"El titular '{titular}' incluye '{tec}', que no está en el CV base. "
            "El titular describe al candidato orientado al puesto, no copia el título "
            "de la oferta: quita esa tecnología."
        )
    if re.match(r"\s*(candidat|application|aplicaci)", titular, re.I):
        v.añade(f"El titular '{titular}' no puede empezar por 'Candidato/Candidatura': "
                "es una línea de perfil profesional (p. ej. 'Técnico de Soporte IT | "
                "Redes y sistemas').")

    # --- la carta no airea carencias: eso es para notas_para_candidato. El 27/10
    #     una carta decía "El CV no recoge experiencia en mainframe, MVS…". ---
    # ("Adjunto mi CV" sí vale: solo se cuenta el CV si va con una negación.)
    _carencias = re.compile(
        r"\bno (recoge|consta|constan|incluye|refleja)\b|\bcarezco\b"
        r"|\b(do not|don't|does not|doesn't) (have|include|show) (any )?(experience|knowledge)\b",
        re.I)
    _cv_neg = re.compile(r"\b(el|mi|my|the) (cv|curr[ií]culum|resume)\b.*\b(no|not|sin)\b"
                         r"|\b(no|not|sin)\b.*\b(el|mi|my|the) (cv|curr[ií]culum|resume)\b",
                         re.I)
    for campo, t in (("enfoque", salida.get("perfil", "")),
                     ("carta", (salida.get("carta") or {}).get("cuerpo", ""))):
        for frase in re.split(r"(?<=[.;:!?])\s+|\n+", str(t or "")):
            if _carencias.search(frase) or _cv_neg.search(frase):
                v.añade(
                    f"La {campo} habla de lo que falta o del propio CV: \"{frase.strip()[:140]}\". "
                    "Las carencias van SOLO a notas_para_candidato; la carta habla en "
                    "positivo de lo que el candidato sí tiene."
                )

    # --- certificaciones EN CURSO no pueden aparecer como habilidad suelta ---
    plano_obtenido = _plano_sin_en_curso(base)
    for _, etiqueta, _ in _hab_planas(salida.get("habilidades")):
        n = norm(etiqueta)
        if n and n in plano and n not in plano_obtenido:
            v.añade(f"Habilidad '{etiqueta}' solo sale de una certificación EN CURSO "
                    "(todavía no obtenida): no se lista como habilidad.")

    # --- huecos sin rellenar: la IA a veces deja "[Tu Nombre]" o "[empresa]" ---
    _carta = salida.get("carta") or {}
    for campo, t in (("perfil", salida.get("perfil", "")),
                     ("titular", salida.get("titular", "")),
                     ("cuerpo de la carta", _carta.get("cuerpo", "")),
                     ("asunto de la carta", _carta.get("asunto", "")),
                     ("saludo de la carta", _carta.get("saludo", "")),
                     ("despedida de la carta", _carta.get("despedida", ""))):
        for hueco in re.findall(r"\[[^\]\n]{1,40}\]", str(t or "")):
            v.añade(f"Hueco sin rellenar {hueco} en el {campo}: "
                    "escribe el texto definitivo, sin plantillas ni corchetes.")

    # --- 8/11: restos de la trampa anti-bot de los portales (RemoteOK) ---
    for campo, t in (("perfil", salida.get("perfil", "")),
                     ("cuerpo de la carta", _carta.get("cuerpo", ""))):
        t = str(t or "")
        if _TAG_BOT.search(t) or re.search(r"mention the word", t, re.I):
            v.añade(f"El {campo} copia la contraseña anti-bot del portal "
                    "(palabra en mayúsculas + tag RM...): quítala, no es parte de la carta.")

    # --- tecnologías: el perfil y la carta no pueden reivindicar herramientas
    #     que el CV base no nombra (salvo diciendo que quiere aprenderlas) ---
    puesto_oferta = (oferta or {}).get("puesto", "")
    for t in (salida.get("perfil", ""),
              (salida.get("carta") or {}).get("cuerpo", "")):
        for tec, frase in _tecnologias_no_respaldadas(t, plano, puesto_oferta):
            v.añade(
                f"Tecnología no respaldada por el CV base: '{tec}' en "
                f"\"{frase[:120]}\". Quítala, o reformula para decir que quiere "
                "aprenderla en lugar de afirmar que la domina."
            )

    return v


# --------------------------------------------------------------------------- #
# Adaptación
# --------------------------------------------------------------------------- #
SISTEMA_TAILOR = """Eres un seleccionador de contenido para currículums ATS.

Recibes el CV REAL de un candidato (con cada elemento numerado) y una oferta.

MUY IMPORTANTE: **NO redactas el currículum.** No reescribes ni parafraseas la
experiencia. Tu salida son ÍNDICES: dices qué se enseña y en qué orden. El
programa copiará después el texto original palabra por palabra.

TU TRABAJO:
1. Ordenar las experiencias por relevancia para la oferta (por índice).
2. Para cada experiencia, elegir qué bullets se muestran y en qué orden (por
   índice). Puedes omitir los que no aporten nada a esta oferta, pero NO puedes
   cambiarles ni una palabra. Deja al menos uno por experiencia.
3. Ordenar las certificaciones poniendo delante las que pide la oferta.
4. MONTAR LA LISTA DE HABILIDADES PARA ESTA OFERTA. Aquí sí se edita:
   - "mostrar": los índices de las habilidades del CV base que sirven para esta
     oferta, en orden de relevancia. Descarta las que no aporten nada al puesto.
   - "anadir": términos de la oferta que puedes reivindicar porque YA ESTÁN
     ESCRITOS, palabra por palabra, en el CV base (en un bullet, una
     certificación o la formación). Copia el término tal y como aparece en el
     CV base, no como lo escribe la oferta. Para cada uno indica en "respaldo"
     de dónde sale. Si la oferta pide algo que el CV base no dice en ningún
     sitio, NO lo añadas: va a "notas_para_candidato".
   El resultado debe tener entre 8 y 14 habilidades en total, técnicas primero.
   Cada habilidad añadida ha de ser una competencia con sentido por sí sola
   ("Soporte técnico", "Gestión de inventario", "Automatización con Python"),
   NUNCA una palabra suelta genérica ("incidencias", "configuración",
   "servidores", "informática", "FP") ni el nombre de una certificación EN
   CURSO (p. ej. "CCNA"), ni un bullet entero: máximo 4-5 palabras.
5. Escribir SOLO dos textos nuevos y cortos:
   - "titular": una línea (máx. 90 caracteres) que describe al candidato
     orientado al puesto, con el vocabulario de la oferta. Sin inventar
     seniority ni funciones, y SIN tecnologías que el CV no tenga aunque
     salgan en el título de la oferta (si la oferta es "Cloud Security
     Specialist (AWS)" y el CV no dice AWS, el titular no lleva AWS). No
     empieces por "Candidato a" ni "Candidatura": es un titular de perfil.
   - "enfoque": 2-3 frases que expliquen por qué encaja, apoyándose ÚNICAMENTE
     en hechos que ya están en el CV base. Nada de cifras nuevas. SIEMPRE en
     PRIMERA PERSONA ("despliego", "integro", "cuento con"), nunca en tercera
     ("despliega", "cuenta con", "su experiencia"): es el propio candidato
     hablando de sí mismo, no una descripción externa.
6. Elegir palabras clave ATS que el CV base ya respalde.
7. Escribir la carta de presentación (200-260 palabras), concreta y sin adular.
   Habla en positivo de lo que el candidato SÍ tiene. Nunca menciones "el CV"
   ni enumeres lo que falta ("no recoge", "no consta", "carezco"): las
   carencias van SOLO a "notas_para_candidato". La "despedida" es solo la fórmula
   de cortesía EN EL IDIOMA DE LA CARTA ("Atentamente," / "Ben cordialment," /
   "Kind regards,"): el programa añade la firma con el nombre real, así que
   no escribas el nombre ni huecos como [Nombre].
8. "notas_para_candidato" van SIEMPRE en castellano (son para el candidato, no para la empresa).

PROHIBIDO: inventar empresas, puestos, fechas, titulaciones, certificaciones,
tecnologías o métricas. Prohibido atribuirle funciones que el CV no diga.

CERTIFICACIONES EN CURSO: las marcadas [EN CURSO, NO OBTENIDA] todavía no las
tiene. Puedes ordenarlas y mencionarlas, pero NUNCA como obtenidas: ni en el
"enfoque" ni en la carta escribas "dispongo de", "cuento con", "certificado en"
ni "respaldado por" refiriéndote a ellas. Si las nombras, di explícitamente que
están en curso (p. ej. "actualmente cursando el CCNA").

Escribe en el idioma de la oferta (es/ca/en). Sobrio y profesional."""


def _catalogo(base: dict) -> str:
    """El CV base numerado, para que la IA responda con índices y no con frases."""
    L = []
    L.append("EXPERIENCIA (usa estos índices):")
    for i, e in enumerate(base.get("experiencia") or []):
        L.append(f'  [{i}] {e.get("puesto","")} @ {e.get("empresa","")} '
                 f'({e.get("fechas_texto","")})')
        for j, b in enumerate(e.get("bullets") or []):
            L.append(f'      ({i}.{j}) {b}')
    L.append("")
    L.append("CERTIFICACIONES (índices):")
    for i, c in enumerate(base.get("certificaciones") or []):
        nom = c if isinstance(c, str) else c.get("nombre", "")
        emi = "" if isinstance(c, str) else f' — {c.get("emisor","")}'
        est = "" if isinstance(c, str) else str(c.get("estado", "")).strip().lower()
        marca = "  [EN CURSO, NO OBTENIDA]" if est in ("en curso", "cursando") else ""
        L.append(f"  [{i}] {nom}{emi}{marca}")
    L.append("")
    L.append("FORMACIÓN (referencia: sus palabras también respaldan habilidades):")
    for f in base.get("formacion") or []:
        L.append(f'  - {f.get("titulo","")} — {f.get("centro","")} '
                 f'({f.get("fechas_texto","")})')
    L.append("")
    L.append("HABILIDADES DEL CV BASE (índices; elige cuáles se enseñan):")
    for grupo, valor, i in _hab_planas(base.get("habilidades")):
        L.append(f"  [{i}] {valor}" + (f"  ({grupo})" if grupo else ""))
    L.append("")
    # 8/11: sin esto la IA anotaba "no acredita catalán/castellano/inglés"
    L.append("IDIOMAS DEL CV (dato real, no hace falta elegirlos):")
    for i in base.get("idiomas") or []:
        if isinstance(i, dict):
            L.append(f'  - {i.get("idioma", "")}: {i.get("nivel", "")}')
    _ub = (base.get("personal") or {}).get("ubicacion", "")
    if _ub:
        L.append(f"RESIDE EN: {_ub}")
    L.append("")
    L.append("PERFIL ACTUAL (referencia, no lo copies tal cual):")
    L.append("  " + str(base.get("perfil", ""))[:600])
    return "\n".join(L)


def _prompt(base: dict, oferta: dict, feedback: list[str] | None = None) -> str:
    esquema = """{
  "titular": "una línea, máx 90 caracteres, orientada al puesto",
  "enfoque": "2-3 frases apoyadas solo en hechos del CV base, en 1a persona",
  "orden_experiencia": [0, 2, 1],
  "bullets": {"0": [1, 0, 3], "1": [0], "2": [0, 1]},
  "orden_certificaciones": [4, 0, 7],
  "habilidades": {
    "mostrar": [1, 0, 5],
    "anadir": [
      {"nombre": "término copiado del CV base", "grupo": "tecnicas|blandas",
       "respaldo": "bullet 0.1 | certificación 3 | formación"}
    ]
  },
  "palabras_clave_ats": ["términos de la oferta que el CV ya respalda"],
  "carta": {"asunto":"", "saludo":"", "cuerpo":"texto con \\n\\n entre párrafos",
            "despedida":""},
  "notas_para_candidato": ["requisitos de la oferta que el CV NO cubre"]
}"""
    p = [
        "CV BASE NUMERADO (única fuente permitida):",
        _catalogo(base),
        "",
        "OFERTA:",
        json.dumps({k: v for k, v in oferta.items() if k != "texto"},
                   ensure_ascii=False, indent=1),
        "",
        "TEXTO ÍNTEGRO DE LA OFERTA:",
        str(oferta.get("texto", ""))[:12000],
        "",
        "Devuelve EXACTAMENTE este JSON (índices, no frases):",
        esquema,
        "",
        'En "bullets" la clave es el índice de la experiencia (como texto) y el '
        "valor la lista ordenada de índices de bullets de ESA experiencia. "
        "Incluye todas las experiencias que pongas en orden_experiencia.",
        "",
        'En "habilidades" NO copies la lista entera del base: selecciona. Y antes '
        'de meter algo en "anadir", busca esas palabras en el CV BASE NUMERADO de '
        "arriba; si no están escritas allí, no vale.",
    ]
    idi = str(oferta.get("idioma_oferta") or "es")[:2]
    p += ["",
          f"IDIOMA: escribe titular, enfoque y TODA la carta en "
          f"{IDIOMAS_SOPORTADOS.get(idi, 'castellano')} ({idi})."
          + (f" La oferta está en '{oferta['idioma_original']}', idioma que no "
             "se redacta: se usa inglés." if oferta.get("idioma_original") else "")]
    if feedback:
        p += ["",
              "TU INTENTO ANTERIOR FUE RECHAZADO. Corrige EXACTAMENTE esto:",
              "\n".join(f"- {e}" for e in feedback)]
    return "\n".join(p)


def _hab_planas(hab):
    """Aplana las habilidades a (grupo, valor, indice). Acepta lista o dict."""
    out, i = [], 0
    if isinstance(hab, dict):
        for grupo, lista in hab.items():
            for v in (lista or []):
                out.append((grupo, v if isinstance(v, str) else v.get("nombre", ""), i))
                i += 1
    else:
        for v in (hab or []):
            out.append(("", v if isinstance(v, str) else v.get("nombre", ""), i))
            i += 1
    return out


MAX_HABILIDADES = 14

# 27/10: la IA rellenaba la caja de habilidades con palabras sueltas sacadas de
# un bullet o de la formación ("FP", "incidencias", "configuración",
# "servidores", "informática"). Pasaban el validador (están escritas en el
# base) pero en un CV quedan como relleno. Las añadidas de UNA palabra solo
# valen si son un término técnico con nombre propio.
_GENERICAS = {
    "fp", "informatica", "incidencias", "incidencia", "resolucion", "configuracion",
    "servidores", "servidor", "sistemas", "sistema", "equipos", "equipo", "gestion",
    "soporte", "mantenimiento", "despliegue", "despliegues", "administracion",
    "integracion", "automatizacion", "inventario", "pedidos", "procesos", "tareas",
    "datos", "entornos", "eventos", "productos", "plataformas", "modelos", "red",
    "redes", "nube", "tecnologia", "tecnologico", "infraestructura", "flujos",
    "puesta", "punto", "seguridad", "security", "support", "it",
}


def _habilidad_presentable(nombre, plano_obtenido: str) -> str:
    """Filtra y pule una habilidad AÑADIDA por la IA. Devuelve '' si se descarta."""
    nombre = " ".join(str(nombre or "").split()).strip(" .,;:")
    n = norm(nombre)
    if not n or len(n) < 3:
        return ""
    if len(n.split()) == 1 and n in _GENERICAS:
        return ""
    # ni bullets enteros metidos como habilidad ("Soporte técnico y resolución
    # de incidencias in situ en entornos exigentes", visto el 27/10)
    if len(n.split()) > 5 or len(nombre) > 45:
        return ""
    # Sin respaldo en lo OBTENIDO (inventada, o solo sale de una certificación
    # EN CURSO como "CCNA") -> fuera. Nada inventado llega al CV.
    if n not in plano_obtenido:
        return ""
    return nombre[0].upper() + nombre[1:]


def _habilidades_para_oferta(base: dict, plan: dict):
    """Monta la lista de habilidades de ESTA oferta.

    A diferencia del resto del CV, aquí la IA sí edita: elige qué habilidades
    del base se enseñan, en qué orden, y puede añadir términos de la oferta.
    Lo que no puede es inventarse nada: `validar()` comprueba después que cada
    habilidad añadida esté escrita literalmente en el CV base.

    Se conserva la forma del base (dict de grupos o lista plana) y se protegen
    las habilidades con nivel declarado (`habilidades_nivel`), que son las que
    pintan los anillos de la plantilla Canva.
    """
    hab = base.get("habilidades") or []
    planas = _hab_planas(hab)
    if not planas:
        return hab

    pedido = plan.get("habilidades")
    if not isinstance(pedido, dict):                 # formato antiguo: solo orden
        pedido = {"mostrar": plan.get("orden_habilidades") or []}

    grupo_por_indice = {i: g for g, _, i in planas}
    grupo_defecto = planas[0][0]

    elegidas: list[tuple[str, str]] = []             # (grupo, etiqueta)
    vistas: set[str] = set()

    def añadir(grupo: str, etiqueta: str) -> None:
        etiqueta = str(etiqueta or "").strip()
        n = norm(etiqueta)
        if not n or n in vistas:
            return
        # Casi-duplicados: "inteligencia artificial" no aporta nada junto a
        # "inteligencia artificial aplicada" ya elegida (o al revés).
        if any(n in v or v in n for v in vistas):
            return
        vistas.add(n)
        elegidas.append((grupo if grupo in {g for g, _, _ in planas} else grupo_defecto,
                         etiqueta))

    for x in pedido.get("mostrar") or []:
        k = _entero(x, len(planas))
        if k is not None:
            añadir(grupo_por_indice[k], planas[k][1])

    plano_obtenido = _plano_sin_en_curso(base)
    for extra in pedido.get("anadir") or []:
        if isinstance(extra, str):
            grupo, nombre = grupo_defecto, extra
        elif isinstance(extra, dict):
            grupo, nombre = str(extra.get("grupo") or grupo_defecto), extra.get("nombre", "")
        else:
            continue
        nombre = _habilidad_presentable(nombre, plano_obtenido)
        if nombre:
            añadir(grupo, nombre)

    if not elegidas:                                  # la IA no eligió: se enseñan todas
        for grupo, valor, _ in planas:
            añadir(grupo, valor)

    del elegidas[MAX_HABILIDADES:]
    vistas = {norm(e) for _, e in elegidas}

    # los anillos de la plantilla Canva salen de estas: nunca se pierden
    protegidas = {str(k).strip().lower() for k in (base.get("habilidades_nivel") or {})}
    for grupo, valor, _ in planas:
        if str(valor).strip().lower() in protegidas and norm(valor) not in vistas:
            vistas.add(norm(valor))
            elegidas.append((grupo, valor))

    if isinstance(hab, dict):
        salida = {g: [] for g in hab}
        for grupo, valor in elegidas:
            salida.setdefault(grupo, []).append(valor)
        return {g: lista for g, lista in salida.items() if lista}
    return [valor for _, valor in elegidas]


def _entero(x, tope: int):
    """Convierte a índice válido o None."""
    try:
        n = int(str(x).strip())
    except (TypeError, ValueError):
        return None
    return n if 0 <= n < tope else None


def montar(base: dict, plan: dict) -> dict:
    """Construye el CV adaptado copiando el texto del base LITERALMENTE.

    La IA solo ha dicho qué se enseña y en qué orden; aquí no se redacta nada.
    """
    exp_base = base.get("experiencia") or []
    cert_base = base.get("certificaciones") or []

    orden = [i for i in (_entero(x, len(exp_base)) for x in
                         (plan.get("orden_experiencia") or [])) if i is not None]
    # lo que la IA se haya dejado, va detrás en el orden original: nunca se pierde
    orden += [i for i in range(len(exp_base)) if i not in orden]

    mapa = plan.get("bullets") or {}
    experiencia = []
    for i in orden:
        original = exp_base[i]
        bl = original.get("bullets") or []
        pedidos = mapa.get(str(i), mapa.get(i)) or []
        idx = [j for j in (_entero(x, len(bl)) for x in pedidos) if j is not None]
        vistos, limpio = set(), []
        for j in idx:
            if j not in vistos:
                vistos.add(j)
                limpio.append(j)
        if not limpio:                      # si la IA no eligió, se enseñan todos
            limpio = list(range(len(bl)))
        e = dict(original)                  # empresa, puesto, fechas: tal cual
        e["bullets"] = [bl[j] for j in limpio]
        experiencia.append(e)

    def _ordenar(lista, indices):
        vistos, out = set(), []
        for x in indices or []:
            k = _entero(x, len(lista))
            if k is not None and k not in vistos:
                vistos.add(k)
                out.append(lista[k])
        out += [v for n, v in enumerate(lista) if n not in vistos]
        return out

    titular = str(plan.get("titular") or "").strip()[:90]
    enfoque = str(plan.get("enfoque") or "").strip()

    # Despedida: solo la fórmula de cortesía. La IA dejaba "Atentamente,\n
    # [Nombre del candidato]" o "El candidato" y eso costaba un reintento
    # entero (4 de 20 ofertas el 27/10). La firma la pone la plantilla.
    carta = dict(plan.get("carta") or {})
    if carta.get("despedida"):
        nombre = norm((base.get("personal") or {}).get("nombre", ""))
        lineas = [l.strip() for l in str(carta["despedida"]).splitlines() if l.strip()]
        lineas = [l for l in lineas
                  if not re.fullmatch(r"\[[^\]]*\]", l)
                  and norm(l) not in (nombre, "el candidato", "la candidata", "the candidate")]
        carta["despedida"] = lineas[0] if lineas else ""

    # Palabras clave ATS: el README promete "las que tu CV ya respalda". Se
    # quedan solo las que tienen todas sus palabras con contenido en el base
    # ('hardware troubleshooting' o 'end user support' no lo están).
    plano = texto_plano_base(base)
    claves = []
    for k in plan.get("palabras_clave_ats") or []:
        pal = [w for w in norm(k).split() if len(w) > 3]
        if pal and all(re.search(rf"(?<!\w){re.escape(w)}", plano) for w in pal) \
                and k not in claves:
            claves.append(k)

    notas = list(plan.get("notas_para_candidato") or [])

    return {
        "personal": base.get("personal", {}),
        "titular": titular,
        # el perfil mostrado es el enfoque corto; si la IA no lo dio, el del base
        "perfil": enfoque or base.get("perfil", ""),
        "experiencia": experiencia,
        "formacion": base.get("formacion") or [],
        "certificaciones": _ordenar(cert_base, plan.get("orden_certificaciones")),
        "habilidades": _habilidades_para_oferta(base, plan),
        "idiomas": base.get("idiomas") or [],
        "proyectos": base.get("proyectos") or [],
        "palabras_clave_ats": claves,
        "carta": carta,
        "notas_para_candidato": notas,
    }


def adaptar(base: dict, oferta: dict, intentos: int = MAX_INTENTOS,
            progreso=None) -> tuple[dict, Validacion]:
    """Devuelve (cv_adaptado, validación). Lanza RuntimeError si nunca pasa el filtro.

    `progreso` es un callable opcional que recibe un texto por cada paso; lo usa
    la web para ir contando lo que pasa mientras el usuario espera.
    """
    def avisar(msg: str) -> None:
        if progreso:
            progreso(msg)

    feedback: list[str] = []
    ultima = Validacion(["sin intentos"])
    for n in range(1, intentos + 1):
        log(f"adaptando CV (intento {n}/{intentos})")
        avisar(
            "Eligiendo qué destacar de tu CV para este puesto…" if n == 1
            else f"Corrigiendo {len(feedback)} dato(s) que no cuadraban (intento {n}/{intentos})…"
        )
        if ai.es_demo():
            from . import demo_ia, traduccion
            plan = demo_ia.plan(base, oferta, traduccion.cargar())
        else:
            plan = ai.preguntar_json(
                _prompt(base, oferta, feedback), perfil="smart", system=SISTEMA_TAILOR
            )
        if not isinstance(plan, dict):
            feedback = ["La respuesta no era un objeto JSON con el plan de índices."]
            continue
        # El CV se ENSAMBLA en Python copiando el texto del base palabra por palabra.
        salida = montar(base, plan)
        avisar("Comprobando que no se haya tocado tu experiencia…")
        ultima = validar(base, salida, oferta)
        if ultima.ok:
            log("validación anti-alucinación: OK")
            if oferta.get("idioma_original"):
                salida["notas_para_candidato"].insert(
                    0, f"La oferta está en '{oferta['idioma_original']}' (no es "
                    "castellano, catalán ni inglés): la carta se ha escrito en inglés. "
                    "Comprueba si piden ese idioma.")
            return salida, ultima
        log(f"rechazado: {len(ultima.errores)} problema(s)")
        for e in ultima.errores[:6]:
            log(f"  - {e}")
        feedback = ultima.errores
        if ai.es_demo():          # el motor demo es determinista: reintentar no cambia nada
            break
    raise RuntimeError(
        "El modelo no consiguió generar un CV sin invenciones tras "
        f"{intentos} intentos. Último veredicto:\n  - "
        + "\n  - ".join(ultima.errores[:15])
    )
